// SPDX-License-Identifier: FSL-1.1-MIT
//! The drawer at the side of the phone. Closed it is a tab, pulled a little a rail of symbols, and all the way out tools
//! with their names. By itself it comes out to say who works with the iPhone, and to ask.
//!
//! It lies behind the phone, so its inner side is never seen. All places here are measured from the corner of its visible
//! part at the top left, on whichever side of the phone it hangs.

use serde::{Deserialize, Serialize};
use windows::core::Result;

use crate::anim::{Fade, Spring, Time, step};
use crate::canvas::{Canvas, Group};
use crate::geometry::{Point, Rect, corners, point, rect, rounded};
use crate::icons::{self, Icon};
use crate::text::{Font, Lettering};
use crate::theme::{LOST, Surface, drawer as t, motion, ui as blocks};
use crate::ui::{Rank, Row, State, Ui};
use crate::words::{Language, Words};

/// How far the person has pulled it out.
#[derive(Clone, Copy, Debug, Default, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Width {
    #[default]
    Closed,
    Narrow,
    Wide,
}

impl Width {
    /// What a hand has pulled out that holds the outer edge there. `k`: how large one unit is.
    pub fn at(wide: f32, k: f32) -> Width {
        match wide / k {
            w if w < (t::GRIP.x + t::RAIL) / 2.0 => Width::Closed,
            w if w < t::NAMES_FROM => Width::Narrow,
            _ => Width::Wide,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    /// Pulls it out as far as the last time, or closes it.
    Grip,
    /// Everything that has no place of its own here.
    More,
    Photo,
    Text,
    Files,
    Skills,
    Settings,
    Previous,
    Play,
    Next,
    /// Mouse and keyboard for the iPhone: now, or another time.
    SetUp,
    Later,
    Pause,
    Resume,
    Yes,
    No,
    /// Do not send it, or do not choose a text after all.
    Stop,
    /// To this PC as well.
    Fetch,
    /// The video as large as on an iPhone on its side, and back.
    Large,
    Small,
}

pub const TOOLS: [Press; 4] = [Press::Photo, Press::Text, Press::Files, Press::Skills];

fn icon(press: Press) -> Icon {
    match press {
        Press::Photo => icons::camera,
        Press::Text => icons::text_frame,
        Press::Files => icons::folder,
        Press::Skills => icons::bolt,
        Press::Settings => icons::gear,
        Press::Previous => icons::previous,
        Press::Play => icons::play,
        Press::Next => icons::next,
        Press::Stop => icons::cross,
        _ => icons::pause,
    }
}

/// Something that an AI may do only if the person says so.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Question {
    pub who: String,
    /// Of a message: what will happen, and for whom it is. For anything else both are empty, and the text says it all.
    pub title: String,
    pub to: String,
    pub text: String,
    pub yes: String,
    pub no: String,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Notice {
    Works {
        who: String,
        doing: String,
    },
    Asks(Question),
    Human,
    /// The picture stopped. It often comes back by itself.
    Interrupted,
    /// Something is on its way to the iPhone, or from there, and then: it has arrived.
    Sends(String),
    Comes(String),
    Done(String),
    /// Something was copied on the iPhone. This PC can have it too.
    Offers,
    /// The iPhone sends only the video that it plays. With a button that makes it large, or small again.
    Film(Option<Press>),
    /// Something is missing or did not work.
    Missing(String),
    /// The picture is there for the first time, and touches are not.
    SetUp,
    /// The person is about to draw a frame around a text.
    Picks,
}

impl Notice {
    /// Same sentence with other words: only the text changes, the rest stays where it is.
    fn like(&self, other: &Notice) -> bool {
        std::mem::discriminant(self) == std::mem::discriminant(other) && !matches!(self, Notice::Asks(_))
    }

    /// Nothing else has room beside it.
    fn is_alone(&self) -> bool {
        matches!(self, Notice::Asks(_) | Notice::SetUp)
    }
}

/// What the iPhone plays.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Song {
    pub title: String,
    pub artist: String,
    pub plays: bool,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Content {
    pub width: Width,
    /// It hangs on the left side of the phone.
    pub left: bool,
    pub notice: Option<Notice>,
    pub song: Option<Song>,
    /// A word next to the title, such as how full the battery is.
    pub state: String,
    /// Something is missing, and what to do was said already.
    pub alert: bool,
}

/// `k`: how large one unit is, in pixels. `most`: how high it may get, in pixels as well.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Fit {
    pub k: f32,
    pub most: f32,
}

#[derive(Clone, Debug, PartialEq)]
enum Piece {
    Text {
        text: String,
        font: Font,
        faint: bool,
        wraps: bool,
        at: Rect,
    },
    Button {
        press: Press,
        rank: Rank,
        text: String,
        at: Rect,
    },
    /// A symbol that can be pressed. `light`: the size of what lights up.
    Sign {
        press: Press,
        size: f32,
        at: Rect,
    },
    Row {
        press: Press,
        text: String,
        at: Rect,
    },
    Line {
        y: f32,
    },
    /// What the notice is about.
    Mark(Rect),
    /// The title of the tools, which opens a menu.
    Head {
        text: String,
        state: String,
        at: Rect,
    },
}

/// A text that may be longer than the room it has.
#[derive(Clone, Debug, PartialEq)]
struct Reading {
    text: String,
    view: Rect,
    high: f32,
}

#[derive(Clone, Debug, PartialEq)]
struct Layout {
    content: Content,
    size: Point,
    corner: f32,
    pieces: Vec<Piece>,
    reading: Option<Reading>,
}

/// Puts one piece after the other. In units, until it is done.
struct Plan<'a> {
    k: f32,
    letters: &'a Lettering,
    words: &'static Words,
    wide: f32,
    /// The free room at both ends. The outer one has the handle.
    ends: [f32; 2],
    pieces: Vec<Piece>,
}

impl Plan<'_> {
    fn text(&mut self, text: &str, font: Font, faint: bool, at: Rect) {
        self.pieces.push(Piece::Text { text: text.to_owned(), font, faint, wraps: false, at });
    }

    fn wrapped(&mut self, text: &str, font: Font, at: Rect) {
        self.pieces.push(Piece::Text { text: text.to_owned(), font, faint: false, wraps: true, at });
    }

    fn button(&mut self, press: Press, rank: Rank, text: &str, at: Rect) {
        self.pieces.push(Piece::Button { press, rank, text: text.to_owned(), at });
    }

    fn size(&self, text: &str, font: Font, width: f32) -> Result<Point> {
        let style = font.at(self.k, crate::theme::BLACK).wrapped();
        Ok(self.letters.measure(text, &style, width * self.k)? * (1.0 / self.k))
    }

    /// The part between the two ends.
    fn inside(&self, y: f32, high: f32) -> Rect {
        rect(self.ends[0], y, self.wide - self.ends[0] - self.ends[1], high)
    }

    /// All that is pressed at the outer edge, and what is said, stays clear of the handle. Returns how high it is.
    fn note(&mut self, notice: &Notice) -> Result<f32> {
        let words = self.words;
        let (head, tail, press) = match notice {
            Notice::Works { who, doing } => (who.as_str(), doing.as_str(), Some((Press::Pause, ""))),
            Notice::Human => (words.in_control, "", Some((Press::Resume, words.resume))),
            Notice::Interrupted => (words.interrupted, "", None),
            Notice::Sends(text) => (text.as_str(), "", Some((Press::Stop, ""))),
            Notice::Comes(text) | Notice::Done(text) | Notice::Missing(text) => (text.as_str(), "", None),
            Notice::Offers => (words.here_too, "", Some((Press::Fetch, words.get))),
            Notice::Film(press) => (words.only_video, "", press.map(|p| (p, if p == Press::Large { words.watch_large } else { words.watch_small }))),
            Notice::Picks => (words.pick, "", Some((Press::Stop, ""))),
            Notice::Asks(_) | Notice::SetUp => unreachable!("these are alone"),
        };
        let whole = self.inside(0.0, 0.0);
        let left = whole.x + t::NOTE_TEXT;
        let press_wide = match press {
            Some((_, "")) => t::SIGN,
            Some((_, text)) => self.size(text, blocks::BUTTON_TEXT, f32::MAX)?.x.ceil() + 2.0 * t::NOTE_BUTTON_AROUND,
            None => 0.0,
        };
        let beside = if press.is_some() { whole.right() - left - press_wide - t::NOTE_GAP } else { whole.right() - left };
        let font = if tail.is_empty() { blocks::TEXT } else { t::NAME };
        // A text beside its button has two lines at most. Otherwise the button goes below.
        let below = press.is_some_and(|p| !p.1.is_empty()) && self.size(head, font, beside)?.y > 2.5 * t::NOTE_LINE;
        let room = if below { whole.right() - left } else { beside };
        let said = if tail.is_empty() { self.size(head, font, room)?.y.max(t::NOTE_LINE) } else { 2.0 * t::NOTE_LINE };
        let extra = if below { t::NOTE_BUTTON + t::NOTE_GAP } else { 0.0 };
        let high = (said + extra + 2.0 * t::NOTE_ABOVE).max(t::NOTE);
        let top = (high - said - extra) / 2.0;
        if tail.is_empty() {
            self.wrapped(head, font, rect(left, top, room, said));
        } else {
            self.text(head, font, false, rect(left, top, room, t::NOTE_LINE));
            self.text(tail, t::DOES, true, rect(left, top + t::NOTE_LINE, room, t::NOTE_LINE));
        }
        let middle = if below { top + t::NOTE_LINE / 2.0 } else { high / 2.0 };
        self.pieces.push(Piece::Mark(Rect::around(point(whole.x + t::NOTE_MARK_AT, middle), t::NOTE_MARK, t::NOTE_MARK)));
        match press {
            Some((press, "")) => {
                self.pieces.push(Piece::Sign { press, size: t::NOTE_SIGN, at: Rect::around(point(whole.right() - t::SIGN / 2.0, middle), t::SIGN, t::SIGN) })
            }
            Some((press, text)) if below => self.button(press, Rank::Quiet, text, rect(left, top + said + t::NOTE_GAP, press_wide, t::NOTE_BUTTON)),
            Some((press, text)) => {
                self.button(press, Rank::Quiet, text, rect(whole.right() - press_wide, middle - t::NOTE_BUTTON / 2.0, press_wide, t::NOTE_BUTTON))
            }
            None => {}
        }
        Ok(high)
    }

    /// The tools with their names, from `top` down. Returns where they end.
    fn tools(&mut self, content: &Content, top: f32) -> f32 {
        let words = self.words;
        let head = self.inside(top, t::HEAD);
        self.pieces.push(Piece::Head { text: words.tools.to_owned(), state: content.state.clone(), at: head });
        self.pieces.push(Piece::Line { y: head.bottom() });
        let mut y = head.bottom() + t::ROWS_AFTER;
        if let Some(song) = &content.song {
            let signs = 3.0 * t::SONG_SIGN;
            let left = head.x + t::SONG_AT;
            let room = head.right() - left - signs - t::NOTE_GAP;
            let lines: &[(&str, Font, bool)] = &[(&song.title, t::SONG, false), (&song.artist, t::ARTIST, true)];
            let lines = &lines[..if song.artist.is_empty() { 1 } else { 2 }];
            let first = y + (t::SONG_HIGH - t::SONG_LINE * lines.len() as f32) / 2.0;
            for (i, (text, font, faint)) in lines.iter().enumerate() {
                self.text(text, *font, *faint, rect(left, first + t::SONG_LINE * i as f32, room, t::SONG_LINE));
            }
            for (i, press) in [Press::Previous, Press::Play, Press::Next].into_iter().enumerate() {
                let at = rect(head.right() - signs + t::SONG_SIGN * i as f32, y + (t::SONG_HIGH - t::SONG_SIGN) / 2.0, t::SONG_SIGN, t::SONG_SIGN);
                self.pieces.push(Piece::Sign { press, size: if press == Press::Play { t::PLAY } else { t::SKIP }, at });
            }
            y += t::SONG_HIGH;
            self.pieces.push(Piece::Line { y });
            y += t::ROWS_AFTER;
        }
        for (press, text) in TOOLS.into_iter().zip([words.photo, words.copy_text, words.tool_files, words.tool_skills]) {
            let at = self.inside(y, t::ROW);
            self.pieces.push(Piece::Row { press, text: text.to_owned(), at });
            y += t::ROW + t::ROW_GAP;
        }
        y += t::ROWS_AFTER;
        self.pieces.push(Piece::Line { y });
        y += t::ROWS_AFTER + t::ROW_GAP;
        let at = self.inside(y, t::ROW);
        self.pieces.push(Piece::Row { press: Press::Settings, text: words.settings.to_owned(), at });
        y + t::ROW + t::BELOW
    }

    /// Everything the person has to know before they say yes, however long it is.
    fn question(&mut self, ask: &Question, most: f32) -> Result<(f32, Reading)> {
        let words = self.words;
        let left = t::ASK_SIDE;
        let right = self.wide - t::ASK_END;
        let beside = left + t::ASK_TEXT;
        self.pieces.push(Piece::Mark(Rect::around(point(left + t::ASK_MARK / 2.0, t::ASK_TITLE), t::ASK_MARK, t::ASK_MARK)));
        let mut y;
        if ask.title.is_empty() {
            let title = words.asks.replace("{}", &ask.who);
            self.text(&title, t::TITLE, false, rect(beside, t::ASK_TITLE - t::TITLE_HIGH / 2.0, right - beside, t::TITLE_HIGH));
            y = t::ASK_TITLE + t::TITLE_HIGH / 2.0 + t::ASK_LINE;
        } else {
            let title = rect(beside, t::ASK_TITLE - t::TITLE_HIGH / 2.0, right - beside, t::TITLE_HIGH);
            self.text(&ask.title, t::TITLE, false, title);
            let who = rect(beside, title.bottom(), right - beside, t::WHO_HIGH);
            self.text(&ask.who, t::WHO, true, who);
            y = who.bottom() + t::ASK_LINE;
            let high = self.size(&ask.to, blocks::TEXT, right - beside)?.y;
            self.text(words.to, blocks::TEXT, true, rect(left, y, beside - left, t::NOTE_LINE));
            self.wrapped(&ask.to, blocks::TEXT, rect(beside, y, right - beside, high));
            y += high + t::ASK_LINE;
        }
        self.pieces.push(Piece::Line { y });
        y += t::ASK_LINE;
        // Two answers side by side, or below each other if one of them has more to say.
        let [yes, no] = [&ask.yes, &ask.no].map(|text| self.size(text, blocks::BUTTON_TEXT, f32::MAX).map(|s| s.x + 2.0 * t::NOTE_BUTTON_AROUND));
        let half = (right - left - t::ANSWERS_GAP) / 2.0;
        let stacked = yes?.max(no?) > half;
        let answers = if stacked { 2.0 * blocks::BUTTON + t::ANSWERS_GAP } else { blocks::BUTTON };
        let end = t::ASK_LINE + 4.0 + answers + t::ASK_BELOW;
        let high = self.size(&ask.text, blocks::TEXT, right - left)?.y;
        let view = rect(left, y, right - left, high.min(most - y - end).max(2.0 * t::NOTE_LINE));
        y = view.bottom() + t::ASK_LINE + 4.0;
        let (first, second) = if stacked {
            (rect(left, y + blocks::BUTTON + t::ANSWERS_GAP, right - left, blocks::BUTTON), rect(left, y, right - left, blocks::BUTTON))
        } else {
            (rect(left, y, half, blocks::BUTTON), rect(left + half + t::ANSWERS_GAP, y, half, blocks::BUTTON))
        };
        self.button(Press::No, Rank::Quiet, &ask.no, first);
        self.button(Press::Yes, Rank::Main, &ask.yes, second);
        Ok((y + answers + t::ASK_BELOW, Reading { text: ask.text.clone(), view, high }))
    }

    /// The picture is there. The rest can wait.
    fn set_up(&mut self) -> Result<f32> {
        let words = self.words;
        let room = rect(t::OFFER_SIDE, t::OFFER_TOP, self.wide - 2.0 * t::OFFER_SIDE, t::TITLE_HIGH);
        self.text(words.picture_on, t::TITLE, false, room);
        let y = room.bottom() + t::OFFER_AFTER;
        let high = self.size(words.use_mouse, blocks::TEXT, room.w)?.y;
        self.wrapped(words.use_mouse, blocks::TEXT, rect(room.x, y, room.w, high));
        let first = rect(room.x, y + high + t::ASK_LINE + 4.0, room.w, blocks::BUTTON);
        self.button(Press::SetUp, Rank::Main, words.set_up, first);
        let second = first.moved(point(0.0, first.h + t::ANSWERS_GAP));
        self.button(Press::Later, Rank::Plain, words.later, second);
        Ok(second.bottom() + t::BELOW)
    }
}

impl Layout {
    fn new(content: Content, Fit { k, most }: Fit, letters: &Lettering, words: &'static Words) -> Result<Layout> {
        let alone = content.notice.as_ref().filter(|n| n.is_alone() || content.width != Width::Wide);
        let wide = match (alone, &content.notice, content.width) {
            (Some(Notice::Asks(_)), ..) => t::ASKS,
            (Some(Notice::SetUp), ..) => t::OFFERS,
            (None, None, Width::Closed) => t::GRIP.x,
            (None, None, Width::Narrow) => t::RAIL,
            (None, None, Width::Wide) => t::TOOLS,
            _ => t::SAYS,
        };
        let ends = if content.left { [t::HANDLE, t::INNER] } else { [t::INNER, t::HANDLE] };
        let mut plan = Plan { k, letters, words, wide, ends, pieces: Vec::new() };
        let (mut corner, mut reading) = (t::CORNER, None);
        let high = match (&content.notice, content.width) {
            (Some(Notice::Asks(ask)), _) => {
                let (high, text) = plan.question(ask, most / k)?;
                reading = Some(text);
                corner = t::CORNER_LARGE;
                high
            }
            (Some(Notice::SetUp), _) => {
                corner = t::CORNER_LARGE;
                plan.set_up()?
            }
            (Some(notice), Width::Wide) => {
                let high = plan.note(notice)?;
                plan.pieces.push(Piece::Line { y: high });
                plan.tools(&content, high)
            }
            (Some(notice), _) => plan.note(notice)?,
            (None, Width::Closed) => {
                corner = t::GRIP_CORNER;
                t::GRIP.y
            }
            (None, Width::Narrow) => {
                for (i, press) in TOOLS.into_iter().enumerate() {
                    let at = Rect::around(point(wide / 2.0, t::RAIL_END + t::RAIL_STEP * i as f32), t::RAIL_LIGHT, t::RAIL_LIGHT);
                    plan.pieces.push(Piece::Sign { press, size: blocks::ICON, at });
                }
                2.0 * t::RAIL_END + t::RAIL_STEP * (TOOLS.len() - 1) as f32
            }
            (None, Width::Wide) => plan.tools(&content, 0.0),
        };
        let mut pieces = plan.pieces;
        for piece in &mut pieces {
            match piece {
                Piece::Text { at, .. }
                | Piece::Button { at, .. }
                | Piece::Sign { at, .. }
                | Piece::Row { at, .. }
                | Piece::Head { at, .. }
                | Piece::Mark(at) => {
                    *at = at.times(k);
                }
                Piece::Line { y } => *y *= k,
            }
        }
        let reading = reading.map(|r| Reading { view: r.view.times(k), high: r.high * k, ..r });
        Ok(Layout { content, size: point((wide * k).round(), (high * k).round()), corner: corner * k, pieces, reading })
    }

    /// How far the text can be scrolled.
    fn rest(&self) -> f32 {
        self.reading.as_ref().map_or(0.0, |r| (r.high - r.view.h).max(0.0))
    }

    /// Where the outer edge can be taken.
    fn handle(&self, k: f32) -> Rect {
        let wide = match (self.content.width, &self.content.notice) {
            (Width::Closed, None) => return rect(0.0, 0.0, self.size.x, self.size.y),
            (Width::Narrow, None) => t::HANDLE_NARROW,
            _ => t::HANDLE,
        } * k;
        rect(if self.content.left { 0.0 } else { self.size.x - wide }, 0.0, wide, self.size.y)
    }

    /// Everything that can be pressed, with its name, in the order of the keyboard.
    fn buttons(&self, words: &Words) -> Vec<(Press, String, Rect)> {
        self.pieces
            .iter()
            .filter_map(|piece| match piece {
                Piece::Button { press, text, at, .. } | Piece::Row { press, text, at } => Some((*press, text.clone(), *at)),
                Piece::Sign { press, at, .. } => Some((*press, name(*press, words).to_owned(), *at)),
                Piece::Head { at, .. } => Some((Press::More, words.more.to_owned(), *at)),
                _ => None,
            })
            .collect()
    }

    fn is_question(&self) -> bool {
        matches!(self.content.notice, Some(Notice::Asks(_)))
    }
}

/// What a symbol without a text is called.
pub fn name(press: Press, words: &Words) -> &'static str {
    match press {
        Press::Photo => words.photo,
        Press::Text => words.copy_text,
        Press::Files => words.tool_files,
        Press::Skills => words.tool_skills,
        Press::Previous => words.previous,
        Press::Play => words.play,
        Press::Next => words.next,
        Press::Pause => words.pause,
        Press::Stop => words.cancel,
        Press::More => words.more,
        _ => words.tools,
    }
}

pub struct Drawer {
    letters: Lettering,
    words: &'static Words,
    fit: Fit,
    shown: Option<Layout>,
    before: Option<Layout>,
    wide: Spring,
    high: Spring,
    corner: Spring,
    fresh: Fade,
    since: Time,
    /// It is out. Otherwise it is behind the phone, or on its way there.
    there: bool,
    /// A hand holds the outer edge.
    held: bool,
    /// The most room that it needs until it rests.
    room: Point,
    /// The mouse is somewhere on it.
    over: bool,
    pub hover: Option<Press>,
    pub pressed: Option<Press>,
    /// The keyboard would press this one.
    pub focus: Option<Press>,
    /// The person draws a frame around a text.
    pub picks: bool,
    scroll: f32,
    /// How much of what is on its way has arrived, if that is known.
    pub part: Option<f32>,
}

/// Everything that is needed to draw it. Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    /// The part that can be seen, in the window.
    pub body: Rect,
    pub corner: f32,
    pub colors: Surface,
    pub glass: bool,
    k: f32,
    left: bool,
    shown: Layout,
    fresh: f32,
    before: Option<Layout>,
    phase: f32,
    over: bool,
    hover: Option<Press>,
    pressed: Option<Press>,
    focus: Option<Press>,
    picks: bool,
    scroll: f32,
    part: Option<f32>,
}

impl Drawer {
    pub fn new(letters: Lettering) -> Drawer {
        let zero = Spring::at(0.0);
        Drawer {
            letters,
            words: Language::default().words(),
            fit: Fit::default(),
            shown: None,
            before: None,
            wide: zero,
            high: zero,
            corner: zero,
            fresh: Fade::at(1.0),
            since: 0.0,
            there: false,
            held: false,
            room: Point::default(),
            over: false,
            hover: None,
            pressed: None,
            focus: None,
            picks: false,
            scroll: 0.0,
            part: None,
        }
    }

    pub fn content(&self) -> Option<&Content> {
        self.shown.as_ref().map(|l| &l.content)
    }

    pub fn notice(&self) -> Option<&Notice> {
        self.content()?.notice.as_ref()
    }

    /// `motion`: with animations.
    pub fn show(&mut self, content: Content, fit: Fit, words: &'static Words, now: Time, motion: bool) -> Result<()> {
        let same_size = fit == self.fit && std::ptr::eq(words, self.words);
        if same_size && Some(&content) == self.content() {
            return Ok(());
        }
        let layout = Layout::new(content, fit, &self.letters, words)?;
        (self.fit, self.words) = (fit, words);
        let old = self.shown.replace(layout);
        let shown = self.shown.as_ref().expect("just set");
        let moves = motion && same_size && old.is_some();
        let feel = moves.then_some(motion::DRAWER);
        if self.there && !self.held {
            self.wide.aim(shown.size.x, now, feel);
        }
        self.high.aim(shown.size.y, now, feel.filter(|_| self.there));
        self.corner.aim(shown.corner, now, feel.filter(|_| self.there));
        let same_place = |old: &Layout| old.content.width == shown.content.width && old.content.left == shown.content.left;
        let steady = old.as_ref().is_some_and(|old| {
            same_place(old)
                && match (&old.content.notice, &shown.content.notice) {
                    (Some(a), Some(b)) => a == b || a.like(b),
                    (a, b) => a.is_none() && b.is_none(),
                }
        });
        if steady {
            return Ok(()); // only a word or a number is another one
        }
        self.fresh = Fade::at(1.0);
        self.before = None;
        if moves {
            self.fresh = Fade::at(0.0);
            self.fresh.aim(1.0, now, motion::DRAWER_TEXT);
            self.before = old;
        }
        (self.since, self.hover, self.pressed, self.focus, self.scroll) = (now, None, None, None, 0.0);
        self.make_room(now);
        Ok(())
    }

    fn make_room(&mut self, now: Time) {
        let Some(shown) = &self.shown else { return };
        let (size, goal) = (self.size(now), if self.held { point(t::SAYS * self.fit.k, shown.size.y) } else { shown.size });
        let most = |a: Point, b: Point| point(a.x.max(b.x), a.y.max(b.y));
        self.room = most(most(size, goal), if self.rests(now) { Point::default() } else { self.room });
    }

    /// Lets it come out from behind the phone.
    pub fn come(&mut self, now: Time, motion: bool) {
        if !std::mem::replace(&mut self.there, true)
            && let Some(shown) = &self.shown
        {
            self.wide.aim(shown.size.x, now, motion.then_some(motion::DRAWER));
            self.make_room(now);
        }
    }

    /// And back.
    pub fn leave(&mut self, now: Time, motion: bool) {
        if std::mem::replace(&mut self.there, false) {
            self.make_room(now);
            self.held = false;
            self.wide.aim(0.0, now, motion.then_some(motion::DRAWER));
        }
    }

    /// The same at once, because the phone itself goes or changes.
    pub fn vanish(&mut self) {
        (self.there, self.held, self.over, self.focus) = (false, false, false, None);
        self.wide = Spring::at(0.0);
    }

    /// Something of it can be seen.
    pub fn is_there(&self, now: Time) -> bool {
        self.shown.is_some() && (self.there || !self.wide.rests(now))
    }

    /// A hand holds the outer edge and has pulled it so far out. Returns how far it goes with it.
    pub fn pull(&mut self, wide: f32, now: Time) -> f32 {
        self.held = true;
        let most = if self.notice().is_some() { t::SAYS } else { t::TOOLS } * self.fit.k;
        let wide = wide.clamp(t::GRIP.x * self.fit.k, most);
        self.wide = Spring::at(wide);
        self.make_room(now);
        wide
    }

    pub fn let_go(&mut self, now: Time, motion: bool) {
        if std::mem::take(&mut self.held)
            && let Some(shown) = &self.shown
        {
            self.wide.aim(shown.size.x, now, motion.then_some(motion::DRAWER));
        }
    }

    pub fn size(&self, now: Time) -> Point {
        point(self.wide.value(now).max(0.0), self.high.value(now).max(0.0))
    }

    /// The most it needs until it rests. Its window is so large, and need not change while it moves.
    pub fn room(&self, now: Time) -> Point {
        if self.rests(now) && !self.held { self.size(now) } else { self.room }
    }

    pub fn rests(&self, now: Time) -> bool {
        self.fresh.rests(now) && self.wide.rests(now) && self.high.rests(now) && self.corner.rests(now)
    }

    /// The mark moves all the time while an AI works or the connection is being looked for.
    pub fn moves(&self) -> bool {
        matches!(self.notice(), Some(Notice::Works { .. } | Notice::Interrupted | Notice::Sends(_) | Notice::Comes(_)))
    }

    /// The mouse is at this place, measured from the corner of the visible part, or nowhere on it.
    pub fn point_at(&mut self, at: Option<Point>, now: Time) {
        self.over = at.is_some();
        self.hover = at.and_then(|at| self.hit(at, now)).flatten();
    }

    /// `Some(None)`: on the drawer, but on nothing that can be pressed.
    pub fn hit(&self, at: Point, now: Time) -> Option<Option<Press>> {
        let shown = self.shown.as_ref().filter(|_| self.there)?;
        let size = self.size(now);
        if !rect(0.0, 0.0, size.x, size.y).contains(at) {
            return None;
        }
        let there = |press: Press| (press != Press::Yes || self.has_read()).then_some(press);
        let found = shown.buttons(self.words).into_iter().find(|b| b.2.contains(at)).map(|b| there(b.0));
        Some(
            found.unwrap_or_else(|| {
                (!shown.content.notice.as_ref().is_some_and(Notice::is_alone) && shown.handle(self.fit.k).contains(at)).then_some(Press::Grip)
            }),
        )
    }

    /// The buttons with their name and place, measured from the corner of the visible part.
    pub fn buttons(&self) -> Vec<(Press, String, Rect)> {
        let Some(shown) = self.shown.as_ref().filter(|_| self.there) else { return Vec::new() };
        let mut all = shown.buttons(self.words);
        all.retain(|b| b.0 != Press::Yes || self.has_read());
        if !shown.content.notice.as_ref().is_some_and(Notice::is_alone) {
            all.push((Press::Grip, self.words.tools.to_owned(), shown.handle(self.fit.k)));
        }
        all
    }

    /// The symbol under the mouse, which has no name beside it.
    pub fn tip(&self) -> Option<(&'static str, Rect)> {
        let shown = self.shown.as_ref().filter(|_| self.there)?;
        shown.pieces.iter().find_map(|piece| match piece {
            Piece::Sign { press, at, .. } if self.hover == Some(*press) => Some((name(*press, self.words), *at)),
            _ => None,
        })
    }

    /// The person has seen the text to its end. Before that nobody can say yes to it.
    pub fn has_read(&self) -> bool {
        self.shown.as_ref().is_none_or(|l| self.scroll + 1.0 >= l.rest())
    }

    /// By so many units, down if positive. True if there is a text to scroll.
    pub fn scroll(&mut self, by: f32) -> bool {
        let rest = self.shown.as_ref().map_or(0.0, Layout::rest);
        self.scroll = (self.scroll + by * self.fit.k).clamp(0.0, rest);
        rest > 0.0
    }

    /// The keyboard goes on to the next button, or begins with the first one.
    pub fn next(&mut self, back: bool) {
        let all: Vec<Press> = self.buttons().into_iter().map(|b| b.0).filter(|p| *p != Press::Grip).collect();
        let last = all.len().saturating_sub(1);
        let at = self.focus.and_then(|focus| all.iter().position(|p| *p == focus));
        let next = match at {
            None => 0,
            Some(i) if back => i.checked_sub(1).unwrap_or(last),
            Some(i) => {
                if i == last {
                    0
                } else {
                    i + 1
                }
            }
        };
        self.focus = all.get(next).copied();
    }

    /// `at`: the corner of the visible part in its window.
    pub fn look(&self, at: Point, colors: Surface, glass: bool, now: Time, motion: bool) -> Option<Look> {
        let shown = self.shown.clone()?;
        let size = self.size(now);
        let fresh = self.fresh.value(now);
        Some(Look {
            body: rect(at.x, at.y, size.x, size.y),
            corner: self.corner.value(now),
            colors,
            glass,
            k: self.fit.k,
            left: shown.content.left,
            shown,
            fresh,
            before: if fresh < 1.0 { self.before.clone() } else { None },
            phase: if motion && self.moves() { step(now - self.since) as f32 } else { 0.0 },
            over: self.over || self.held,
            hover: self.hover,
            pressed: self.pressed,
            focus: self.focus,
            picks: self.picks,
            scroll: self.scroll,
            part: self.part,
        })
    }
}

impl Look {
    /// All of it, with the part behind the phone, and its corners.
    pub fn shape(&self) -> (Rect, [f32; 4]) {
        let (b, r, behind) = (self.body, self.corner, t::BEHIND * self.k);
        let r = r.min(b.w).min(b.h / 2.0);
        if self.left { (rect(b.x, b.y, b.w + behind, b.h), [r, 0.0, 0.0, r]) } else { (rect(b.x - behind, b.y, b.w + behind, b.h), [0.0, r, r, 0.0]) }
    }

    fn state(&self, press: Press) -> State {
        let on = |p: Option<Press>| p == Some(press);
        let off = press == Press::Yes && self.scroll + 1.0 < self.shown.rest();
        State { hover: f32::from(u8::from(on(self.hover))), pressed: on(self.pressed), focus: on(self.focus), off }
    }
}

pub fn draw(c: &Canvas, look: &Look) -> Result<()> {
    let ui = Ui { canvas: c, colors: &look.colors, k: look.k };
    let (whole, round) = look.shape();
    ui.pane(whole, round, look.glass)?;
    c.group(Group { clip: Some(&corners(whole, round)), ..Default::default() }, |c| {
        let ui = Ui { canvas: c, ..ui };
        // The old text is gone before the new one is there; both at once would be hard to read.
        let leaving = (1.0 - look.fresh * motion::DRAWER_LEAVES).max(0.0);
        let arriving = ((look.fresh - motion::DRAWER_ARRIVES) / (1.0 - motion::DRAWER_ARRIVES)).max(0.0);
        if let Some(old) = &look.before {
            c.group(Group { opacity: leaving, ..Default::default() }, |c| contents(&Ui { canvas: c, ..ui }, old, look))?;
        }
        if arriving >= 1.0 {
            contents(&ui, &look.shown, look)
        } else {
            c.group(Group { opacity: arriving, ..Default::default() }, |c| contents(&Ui { canvas: c, ..ui }, &look.shown, look))
        }
    })
}

fn contents(ui: &Ui, layout: &Layout, look: &Look) -> Result<()> {
    let (c, k) = (ui.canvas, ui.k);
    let corner = point(look.body.x, look.body.y);
    for piece in &layout.pieces {
        match piece {
            Piece::Text { text, font, faint, wraps, at } => {
                let style = if *faint { ui.faint(*font) } else { ui.style(*font) };
                c.text(text, &if *wraps { style.wrapped() } else { style }, at.moved(corner))?;
            }
            Piece::Button { press, rank, text, at } => ui.button(at.moved(corner), *rank, text, None, look.state(*press))?,
            Piece::Sign { press, size, at } => {
                let plays = *press == Press::Play && layout.content.song.as_ref().is_some_and(|s| s.plays);
                let icon = if plays { icons::pause } else { icon(*press) };
                ui.tool(at.moved(corner), icon, size * k, *press == Press::Text && look.picks, look.state(*press))?;
            }
            Piece::Row { press, text, at } => {
                let state = look.state(*press);
                // As in a menu: what the mouse is on is blue.
                let selected = state.hover > 0.0 || state.pressed || *press == Press::Text && look.picks;
                ui.row(at.moved(corner), Row { icon: Some(icon(*press)), text, selected }, State { hover: 0.0, ..state })?;
            }
            Piece::Line { y } => {
                let ends = if layout.is_question() {
                    [t::ASK_SIDE, t::ASK_END]
                } else if look.left {
                    [t::HANDLE, t::INNER]
                } else {
                    [t::INNER, t::HANDLE]
                };
                ui.line(corner.x + ends[0] * k, corner.y + y, layout.size.x - (ends[0] + ends[1]) * k)?;
            }
            Piece::Mark(at) => mark(ui, layout, look, at.moved(corner))?,
            Piece::Head { text, state, at } => head(ui, look, text, state, at.moved(corner))?,
        }
    }
    if let Some(reading) = &layout.reading {
        read(ui, reading, look.scroll, corner)?;
    }
    if layout.content.notice.is_none() && layout.content.width == Width::Closed {
        let middle = point(corner.x + layout.size.x / 2.0, corner.y + layout.size.y / 2.0);
        icons::chevron(c, middle, t::GRIP_SIGN * k, if look.left { 2.0 } else { 0.0 }, ui.colors.ink.alpha(if look.over { 1.0 } else { t::GRIP_INK }))?;
        if layout.content.alert {
            c.dot(point(middle.x, corner.y + t::ALERT_DOWN * k), t::ALERT * k, LOST)?;
        }
        return Ok(());
    }
    let alone = layout.content.notice.as_ref().is_some_and(Notice::is_alone);
    let narrow = layout.content.width == Width::Narrow && layout.content.notice.is_none();
    if !alone && (!narrow || look.over) {
        handle(ui, look, if narrow { t::HANDLE_NARROW } else { t::HANDLE })?;
    }
    Ok(())
}

/// Two short lines at the outer edge, which goes where the hand goes.
fn handle(ui: &Ui, look: &Look, room: f32) -> Result<()> {
    let k = ui.k;
    let x = if look.left { look.body.x + room * t::HANDLE_AT * k } else { look.body.right() - room * t::HANDLE_AT * k };
    let ink = ui.colors.ink.alpha(if look.hover == Some(Press::Grip) { t::HANDLE_LIT } else { t::HANDLE_INK });
    for side in [-0.5, 0.5] {
        let line = Rect::around(point(x + side * t::HANDLE_GAP * k, look.body.center().y), t::HANDLE_LINE * k, t::HANDLE_HIGH * k);
        ui.canvas.fill(&rounded(line, line.w / 2.0), ink)?;
    }
    Ok(())
}

fn head(ui: &Ui, look: &Look, text: &str, state: &str, at: Rect) -> Result<()> {
    let (c, k) = (ui.canvas, ui.k);
    let light = look.state(Press::More);
    let sign = point(at.right() - t::HEAD_SIGN_AT * k, at.center().y);
    if light.hover > 0.0 || light.pressed || light.focus {
        let round = Rect::around(sign, t::SIGN * k, t::SIGN * k);
        let color = if light.pressed { ui.colors.pressed } else { ui.colors.hover };
        c.fill(&rounded(round, blocks::LIT_CORNER * k), color)?;
        ui.focus(round, blocks::LIT_CORNER * k, light)?;
    }
    icons::chevron(c, sign, t::HEAD_SIGN * k, 1.0, ui.colors.ink)?;
    let left = at.x + t::HEAD_AT * k;
    let end = sign.x - t::SIGN / 2.0 * k;
    c.text(text, &ui.style(blocks::HEAD), rect(left, at.y, end - left, at.h))?;
    if state.is_empty() {
        return Ok(());
    }
    let style = ui.faint(t::STATE);
    let wide = c.letters.measure(state, &style, f32::MAX)?.x + 1.0;
    let from = left + c.letters.measure(text, &ui.style(blocks::HEAD), f32::MAX)?.x + t::NOTE_GAP * k;
    let x = end - t::STATE_BEFORE * k - wide;
    if x >= from { c.text(state, &style, rect(x, at.y, wide, at.h)) } else { Ok(()) }
}

fn read(ui: &Ui, reading: &Reading, scroll: f32, corner: Point) -> Result<()> {
    let (c, k) = (ui.canvas, ui.k);
    let view = reading.view.moved(corner);
    let style = ui.style(blocks::TEXT).wrapped();
    let text = rect(view.x, view.y - scroll, view.w, reading.high);
    if reading.high <= view.h {
        return c.text(&reading.text, &style, text);
    }
    c.group(Group { clip: Some(&rounded(view, 0.0)), ..Default::default() }, |c| c.text(&reading.text, &style, text))?;
    // How much there is, and where this is in it.
    let track = rect(view.right() + t::SCROLL_AT * k, view.y, t::SCROLL * k, view.h);
    let long = (view.h * view.h / reading.high).max(t::SCROLL_LEAST * k);
    let down = (view.h - long) * (scroll / (reading.high - view.h)).clamp(0.0, 1.0);
    c.fill(&rounded(rect(track.x, track.y + down, track.w, long), track.w / 2.0), ui.colors.ink.alpha(t::HANDLE_INK))
}

fn mark(ui: &Ui, layout: &Layout, look: &Look, at: Rect) -> Result<()> {
    let (c, middle, size, colors) = (ui.canvas, at.center(), at.w, ui.colors);
    let Some(notice) = &layout.content.notice else { return Ok(()) };
    match notice {
        Notice::Works { .. } => icons::wave(c, middle, size, look.phase * motion::WAVE, colors.blue),
        Notice::Done(_) => icons::check(c, middle, size, colors.good),
        Notice::Human => icons::person(c, middle, size, colors.ink),
        Notice::Interrupted => icons::search_ring(c, middle, size, look.phase * motion::SEARCH, colors.faint),
        Notice::Sends(_) | Notice::Comes(_) => match look.part {
            Some(part) => icons::ring(c, middle, size, part, colors.blue),
            None => icons::search_ring(c, middle, size, look.phase * motion::SENDS, colors.blue),
        },
        Notice::Missing(_) => c.dot(middle, size * t::DOT, LOST),
        Notice::Offers => icons::sheets(c, middle, size, colors.ink),
        Notice::Film(_) => icons::film(c, middle, size, colors.ink),
        Notice::Picks => icons::text_frame(c, middle, size, colors.blue),
        Notice::Asks(ask) if ask.title.is_empty() => icons::hand(c, middle, size, colors.ink),
        Notice::Asks(_) => icons::plane(c, middle, size, colors.ink),
        Notice::SetUp => Ok(()),
    }
}
