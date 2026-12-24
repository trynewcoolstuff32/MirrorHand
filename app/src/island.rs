// SPDX-License-Identifier: FSL-1.1-MIT
//! The Dynamic Island. At rest a black pill, otherwise it says in one line who works with the iPhone, or asks.

use windows::core::Result;

use crate::anim::{Fade, Spring, Time, step};
use crate::canvas::{Canvas, Color, Group};
use crate::geometry::{Point, Rect, point, rect, rounded};
use crate::icons;
use crate::text::{Lettering, Style};
use crate::theme::{ASKING, BLACK, HUMAN, LOST, READY, WHITE, WORKING};
use crate::theme::{island as t, motion};
use crate::words::Words;

#[derive(Clone, Debug, PartialEq)]
pub enum Notice {
    Ready(String),
    Works {
        who: String,
        doing: String,
    },
    Asks {
        who: String,
        question: String,
        yes: String,
        no: String,
    },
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
}

impl Notice {
    fn color(&self) -> Color {
        match self {
            Notice::Ready(_) | Notice::Done(_) => READY,
            Notice::Works { .. } | Notice::Sends(_) | Notice::Comes(_) | Notice::Offers => WORKING,
            Notice::Asks { .. } => ASKING,
            Notice::Human => HUMAN,
            Notice::Film(_) => WHITE,
            Notice::Interrupted | Notice::Missing(_) => LOST,
        }
    }

    /// Same sentence with other words: only the text changes, the rest stays where it is.
    fn like(&self, other: &Notice) -> bool {
        std::mem::discriminant(self) == std::mem::discriminant(other) && !matches!(self, Notice::Asks { .. })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    Pause,
    Resume,
    Yes,
    No,
    /// Do not send it.
    Stop,
    /// To this PC as well.
    Fetch,
    /// The video as large as on an iPhone on its side, and back.
    Large,
    Small,
}

/// A text with its place, measured from the top left corner of the island.
#[derive(Clone, Debug, PartialEq)]
struct Line {
    text: String,
    style: Style,
    at: Rect,
}

/// Where everything lies in the finished island.
#[derive(Clone, Debug, PartialEq)]
struct Layout {
    notice: Notice,
    size: Point,
    radius: f32,
    mark: Rect,
    lines: Vec<Line>,
    /// Measured from the top right corner, so that they stay at the end while the island grows.
    buttons: Vec<(Press, String, Rect)>,
}

/// How large things are: `unit` for the phone, `text` for what has to be read, `room` for the widest island.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Fit {
    pub unit: f32,
    pub text: f32,
    pub room: f32,
    /// The picture has a place for the pill. Otherwise the island shows up only when it has something to say.
    pub pill: bool,
    /// So small that only the mark fits.
    pub tiny: bool,
}

impl Layout {
    fn new(notice: Notice, fit: Fit, letters: &Lettering, words: &Words) -> Result<Layout> {
        let k = fit.text;
        if fit.tiny {
            let size = point(fit.unit * t::PILL.x, fit.unit * t::PILL.y);
            let mark = Rect::around(size * 0.5, size.y * t::TINY_MARK, size.y * t::TINY_MARK);
            return Ok(Layout { notice, size, radius: size.y / 2.0, mark, lines: Vec::new(), buttons: Vec::new() });
        }
        match &notice {
            Notice::Asks { .. } => Layout::card(notice, fit, letters),
            Notice::Ready(name) => Layout::pill(&notice, &words.connected.replace("{}", name), "", None, k, fit.room, letters),
            Notice::Works { who, doing } => Layout::pill(&notice, who, doing, Some((Press::Pause, "")), k, fit.room, letters),
            Notice::Human => Layout::pill(&notice, words.in_control, "", Some((Press::Resume, words.resume)), k, fit.room, letters),
            Notice::Interrupted => Layout::pill(&notice, words.interrupted, "", None, k, fit.room, letters),
            Notice::Offers => Layout::pill(&notice, words.here_too, "", Some((Press::Fetch, words.get)), k, fit.room, letters),
            Notice::Film(button) => {
                let button = button.map(|press| (press, if press == Press::Large { words.watch_large } else { words.watch_small }));
                Layout::hint(&notice, words.only_video, button, k, fit.room, letters)
            }
            Notice::Sends(text) => Layout::pill(&notice, text, "", Some((Press::Stop, "")), k, fit.room, letters),
            Notice::Missing(text) if !Layout::fits(text, k, fit.room, letters)? => Layout::hint(&notice, text, None, k, fit.room, letters),
            Notice::Comes(text) | Notice::Done(text) | Notice::Missing(text) => Layout::pill(&notice, text, "", None, k, fit.room, letters),
        }
    }

    /// One line: mark, a name or sentence, what it does, a button.
    fn pill(notice: &Notice, head: &str, tail: &str, button: Option<(Press, &str)>, k: f32, room: f32, letters: &Lettering) -> Result<Layout> {
        let height = t::HEIGHT * k;
        let bold = t::NAME.at(k, WHITE);
        let plain = t::DOES.at(k, WHITE.alpha(t::DOES_INK));
        let label = Layout::label(button, k, letters)?;
        let inside = (height - t::BUTTON * k) / 2.0; // the button follows the round end
        let end = if button.is_some() { t::BUTTON_AFTER * k + label + inside } else { t::END * k };
        let mut x = t::TEXT_AT * k;
        let left = (room - x - end).max(0.0);
        // One pixel more than measured, or rounding would cut the last letter off.
        let head_width = (letters.measure(head, &bold, f32::MAX)?.x + 1.0).min(if tail.is_empty() { left } else { left * t::NAME_MOST });
        let mut lines = vec![Line { text: head.into(), style: bold, at: rect(x, 0.0, head_width, height) }];
        x += head_width;
        let tail_room = left - head_width - t::DOES_AFTER * k;
        if !tail.is_empty() && tail_room > t::DOES_LEAST * k {
            let width = (letters.measure(tail, &plain, f32::MAX)?.x + 1.0).min(tail_room);
            lines.push(Line { text: tail.into(), style: plain, at: rect(x + t::DOES_AFTER * k, 0.0, width, height) });
            x += t::DOES_AFTER * k + width;
        }
        let buttons = button.map(|(press, text)| (press, text.to_owned(), rect(-inside - label, inside, label, t::BUTTON * k)));
        Ok(Layout {
            notice: notice.clone(),
            size: point(x + end, height),
            radius: height / 2.0,
            mark: Rect::around(point(t::MARK_AT * k, height / 2.0), t::MARK * k, t::MARK * k),
            lines,
            buttons: buttons.into_iter().collect(),
        })
    }

    /// Whether a sentence without a button fits into one line.
    fn fits(text: &str, k: f32, room: f32, letters: &Lettering) -> Result<bool> {
        Ok(letters.measure(text, &t::NAME.at(k, WHITE), f32::MAX)?.x <= room - (t::TEXT_AT + t::END) * k)
    }

    /// How wide a button is.
    fn label(button: Option<(Press, &str)>, k: f32, letters: &Lettering) -> Result<f32> {
        let small = t::BUTTON_TEXT.at(k, WHITE);
        Ok(match button {
            Some((_, text)) if !text.is_empty() => letters.measure(text, &small, f32::MAX)?.x + t::BUTTON_AROUND * k,
            Some(_) => t::BUTTON * k,
            None => 0.0,
        })
    }

    /// A sentence that may take two lines, and a button beside it.
    fn hint(notice: &Notice, text: &str, button: Option<(Press, &str)>, k: f32, room: f32, letters: &Lettering) -> Result<Layout> {
        let style = t::HINT.at(k, WHITE.alpha(t::HINT_INK)).wrapped();
        let label = Layout::label(button, k, letters)?;
        let (left, edge) = (t::HINT_AT * k, t::HINT_EDGE * k);
        let end = if button.is_some() { t::BUTTON_AFTER * k + label + edge } else { t::HINT_END * k };
        let said = letters.measure(text, &style, (room - left - end).max(0.0))?;
        // One pixel more than measured, or rounding would break the line once more.
        let (wide, high) = (said.x.ceil() + 1.0, said.y + 2.0 * t::HINT_ABOVE * k);
        let size = point(left + wide + end, high);
        let buttons = button.map(|(press, text)| (press, text.to_owned(), rect(-edge - label, (high - t::BUTTON * k) / 2.0, label, t::BUTTON * k)));
        Ok(Layout {
            notice: notice.clone(),
            size,
            radius: (high / 2.0).min(t::HINT_CORNER * k),
            mark: Rect::around(point(t::HINT_MARK_AT * k, high / 2.0), t::HINT_MARK * k, t::HINT_MARK * k),
            lines: vec![Line { text: text.into(), style, at: rect(left, t::HINT_ABOVE * k, wide, said.y) }],
            buttons: buttons.into_iter().collect(),
        })
    }

    /// A question with two answers.
    fn card(notice: Notice, fit: Fit, letters: &Lettering) -> Result<Layout> {
        let Notice::Asks { who, question, yes, no } = &notice else { unreachable!("only questions have a card") };
        let k = fit.text;
        let width = (t::CARD * k).min(fit.room);
        let (left, right) = (t::CARD_LEFT * k, t::CARD_RIGHT * k);
        let small = t::WHO.at(k, WHITE.alpha(t::WHO_INK));
        let bold = t::QUESTION.at(k, WHITE).wrapped();
        let room = width - left - right;
        let line = letters.measure("X", &bold, room)?.y;
        let question = shorten(question, &bold, room, line * t::QUESTION_LINES, letters)?;
        let tall = letters.measure(&question, &bold, room)?.y;
        let top = t::CARD_TOP * k;
        let lines = vec![
            Line { text: who.clone(), style: small, at: rect(left, top, room, t::WHO_HIGH * k) },
            Line { text: question, style: bold, at: rect(left, top + t::QUESTION_DOWN * k, room, tall) },
        ];
        let buttons_top = top + t::QUESTION_DOWN * k + tall + t::ANSWERS_AFTER * k;
        let (edge, gap, high) = (t::ANSWERS_EDGE * k, t::ANSWERS_GAP * k, t::ANSWER * k);
        let wide = (width - 2.0 * edge - gap) / 2.0;
        let button = |press, text: &String, x: f32| (press, text.clone(), rect(x - width, buttons_top, wide, high));
        let buttons = vec![button(Press::No, no, edge), button(Press::Yes, yes, edge + wide + gap)];
        let size = point(width, buttons_top + high + edge);
        let mark = rect(t::CARD_MARK_AT.x * k, top + t::CARD_MARK_AT.y * k, t::CARD_MARK * k, t::CARD_MARK * k);
        Ok(Layout { size, radius: t::CARD_CORNER * k, mark, lines, buttons, notice })
    }
}

/// Leaves out the end of a text that would need more than `height`.
fn shorten(text: &str, style: &Style, width: f32, height: f32, letters: &Lettering) -> Result<String> {
    let text: String = text.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(400).collect();
    if letters.measure(&text, style, width)?.y <= height * 1.05 {
        return Ok(text);
    }
    let words: Vec<&str> = text.split(' ').collect();
    let (mut fits, mut too_much) = (0, words.len());
    let cut = |n: usize| format!("{}…", words[..n].join(" "));
    while too_much - fits > 1 {
        let middle = usize::midpoint(fits, too_much);
        if letters.measure(&cut(middle), style, width)?.y <= height * 1.05 { fits = middle } else { too_much = middle }
    }
    Ok(cut(fits.max(1)))
}

pub struct Island {
    letters: Lettering,
    fit: Fit,
    shown: Option<Layout>,
    before: Option<Layout>,
    width: Spring,
    height: Spring,
    radius: Spring,
    /// 1 when there is something to say, 0 at rest.
    active: Fade,
    fresh: Fade,
    since: Time,
    pub hover: Option<Press>,
    pub pressed: Option<Press>,
    /// What the pill says at rest, with a red dot: something is missing, and what to do was said already.
    pub alert: Option<&'static str>,
    /// How much of what is on its way has arrived, if that is known.
    pub part: Option<f32>,
}

/// Everything that is needed to draw the island. Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    /// Around the top centre of the screen.
    pub body: Rect,
    radius: f32,
    active: f32,
    shown: Option<Layout>,
    /// How far the new text has appeared, and what it replaces.
    fresh: f32,
    before: Option<Layout>,
    phase: f32,
    hover: Option<Press>,
    pressed: Option<Press>,
    /// With the scaling of its letters, 0 where there is no room for them.
    alert: Option<(&'static str, f32)>,
    part: Option<f32>,
    unit: f32,
}

impl Island {
    pub fn new(letters: Lettering) -> Island {
        let zero = Spring::at(0.0);
        Island {
            letters,
            fit: Fit::default(),
            shown: None,
            before: None,
            width: zero,
            height: zero,
            radius: zero,
            active: Fade::at(0.0),
            fresh: Fade::at(1.0),
            since: 0.0,
            hover: None,
            pressed: None,
            alert: None,
            part: None,
        }
    }

    pub fn notice(&self) -> Option<&Notice> {
        self.shown.as_ref().map(|l| &l.notice)
    }

    /// Shows `notice` in the given size. `motion`: with animations.
    pub fn show(&mut self, notice: Option<Notice>, fit: Fit, words: &Words, now: Time, motion: bool) -> Result<()> {
        let resized = fit != self.fit;
        if !resized && notice.as_ref() == self.notice() {
            return Ok(());
        }
        self.fit = fit;
        let layout = notice.map(|n| Layout::new(n, fit, &self.letters, words)).transpose()?;
        let old = std::mem::replace(&mut self.shown, layout);
        let moves = motion && !resized;
        let (size, radius) = match &self.shown {
            Some(l) => (l.size, l.radius),
            None if fit.pill => (t::PILL * fit.unit, t::PILL.y * fit.unit / 2.0),
            None => (point(t::PILL.y, t::PILL.y) * fit.unit, t::PILL.y * fit.unit / 2.0),
        };
        let feel = moves.then_some(if size.x * size.y >= self.width.target() * self.height.target() { motion::ISLAND_GROWS } else { motion::ISLAND_SHRINKS });
        self.width.aim(size.x, now, feel);
        self.height.aim(size.y, now, feel);
        self.radius.aim(radius, now, feel);
        self.active.aim(if self.shown.is_some() { 1.0 } else { 0.0 }, now, if moves { motion::ISLAND_IN } else { 0.0 });
        self.fresh = Fade::at(1.0);
        self.before = None;
        if moves {
            self.fresh = Fade::at(0.0);
            self.fresh.aim(1.0, now, motion::ISLAND_TEXT);
            self.before = old;
        }
        let same = self.before.as_ref().zip(self.shown.as_ref()).is_some_and(|(a, b)| a.notice.like(&b.notice));
        if !same {
            (self.since, self.hover, self.pressed) = (now, None, None);
        }
        Ok(())
    }

    /// As high as it is or is going to be.
    pub fn height(&self) -> f32 {
        self.height.target()
    }

    pub fn rests(&self, now: Time) -> bool {
        self.fresh.rests(now) && self.active.rests(now) && self.width.rests(now) && self.height.rests(now) && self.radius.rests(now)
    }

    /// The mark moves all the time while an AI works or the connection is being looked for.
    pub fn moves(&self) -> bool {
        matches!(self.notice(), Some(Notice::Works { .. } | Notice::Interrupted | Notice::Sends(_) | Notice::Comes(_)))
    }

    pub fn look(&self, now: Time, motion: bool) -> Look {
        let (w, h) = (self.width.value(now).max(0.0), self.height.value(now).max(0.0));
        let fresh = self.fresh.value(now);
        let phase = if motion && self.moves() { step(now - self.since) as f32 } else { 0.0 };
        Look {
            body: rect(-w / 2.0, 0.0, w, h),
            radius: self.radius.value(now),
            active: self.active.value(now) * if self.fit.pill { 0.0 } else { 1.0 } + if self.fit.pill { 1.0 } else { 0.0 },
            shown: self.shown.clone(),
            fresh,
            before: if fresh < 1.0 { self.before.clone() } else { None },
            phase,
            hover: self.hover,
            pressed: self.pressed,
            alert: self
                .alert
                .filter(|_| self.shown.is_none() && self.fit.pill)
                .map(|text| (text, if self.fit.tiny { 0.0 } else { self.fit.text.min(self.fit.unit * t::ALERT_MOST) })),
            part: self.part,
            unit: self.fit.unit,
        }
    }

    /// What lies under a point (measured from the top centre of the screen). `Some(None)`: the island, but no button.
    /// At rest it lets everything through to the iPhone.
    pub fn hit(&self, at: Point, now: Time) -> Option<Option<Press>> {
        let shown = self.shown.as_ref()?;
        let (w, h) = (self.width.value(now), self.height.value(now));
        let body = rect(-w / 2.0, 0.0, w, h);
        body.contains(at).then(|| {
            let corner = point(body.right(), 0.0);
            let around = 5.0 * self.fit.text; // easier to hit than to see
            shown.buttons.iter().find(|b| b.2.moved(corner).inset(-around).contains(at)).map(|b| b.0)
        })
    }

    /// The buttons with their text and their place, measured from the top centre of the island.
    pub fn buttons(&self) -> impl Iterator<Item = (Press, &str, Rect)> {
        let shown = self.shown.iter();
        shown.flat_map(|l| l.buttons.iter().map(|b| (b.0, b.1.as_str(), b.2.moved(point(l.size.x / 2.0, 0.0)))))
    }
}

/// Draws the island with its top centre at `at`.
pub fn draw(canvas: &Canvas, look: &Look, at: Point) -> Result<()> {
    if look.active <= 0.0 || look.body.w < 1.0 {
        return Ok(());
    }
    let body = look.body.moved(at);
    let shape = rounded(body, look.radius);
    canvas.group(Group { opacity: look.active, ..Default::default() }, |c| {
        if look.shown.is_some() {
            c.blurred(t::SHADOW.blur * look.unit, |c| {
                c.fill(&rounded(body.moved(point(0.0, t::SHADOW.down * look.unit)), look.radius), BLACK.alpha(t::SHADOW.dark))
            })?;
        }
        c.fill(&shape, t::GROUND)?;
        if look.shown.is_some() {
            let line = look.unit.max(1.0);
            c.stroke(&rounded(body.inset(line / 2.0), look.radius - line / 2.0), line, t::LINE_COLOR)?;
        }
        if let Some((text, k)) = look.alert {
            let style = t::ALERT.at(k.max(0.1), WHITE.alpha(t::ALERT_INK));
            let wide = if k > 0.0 { c.letters.measure(text, &style, f32::MAX)?.x + 1.0 } else { 0.0 };
            let whole = wide + if k > 0.0 { t::ALERT_AT * k } else { 0.0 };
            let x = body.center().x - whole / 2.0;
            c.dot(point(x + if k > 0.0 { t::ALERT_DOT_AT * k } else { 0.0 }, body.center().y), t::ALERT_DOT * look.unit, LOST)?;
            if k > 0.0 {
                c.text(text, &style, rect(x + t::ALERT_AT * k, body.y, wide, body.h))?;
            }
        }
        c.group(Group { clip: Some(&shape), ..Default::default() }, |c| contents(c, look, body))
    })
}

fn contents(c: &Canvas, look: &Look, body: Rect) -> Result<()> {
    let steady = look.before.as_ref().zip(look.shown.as_ref()).is_some_and(|(a, b)| a.notice.like(&b.notice));
    // The old text is gone before the new one is there; both at once would be hard to read.
    let (leaving, arriving) =
        ((1.0 - look.fresh * motion::ISLAND_LEAVES).max(0.0), ((look.fresh - motion::ISLAND_ARRIVES) / (1.0 - motion::ISLAND_ARRIVES)).max(0.0));
    if let Some(old) = &look.before {
        appearing(c, body, leaving, |c| texts(c, old, body))?;
        if !steady {
            appearing(c, body, leaving, |c| marks(c, old, look, body))?;
        }
    }
    if let Some(new) = &look.shown {
        appearing(c, body, arriving, |c| texts(c, new, body))?;
        appearing(c, body, if steady { 1.0 } else { arriving }, |c| marks(c, new, look, body))?;
    }
    Ok(())
}

/// Things come out of a slight blur and grow a little, as on the iPhone.
fn appearing(c: &Canvas, body: Rect, there: f32, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
    if there >= 1.0 {
        return draw(c);
    }
    let group =
        Group { opacity: there, scale: 1.0 - motion::ISLAND_TEXT_GROWS + motion::ISLAND_TEXT_GROWS * there, around: body.center(), ..Default::default() };
    c.group(group, |c| if there > 0.0 { c.blurred((1.0 - there) * motion::ISLAND_TEXT_BLUR, draw) } else { Ok(()) })
}

fn texts(c: &Canvas, layout: &Layout, body: Rect) -> Result<()> {
    let corner = point(body.x, body.y);
    layout.lines.iter().try_for_each(|l| c.text(&l.text, &l.style, l.at.moved(corner)))
}

fn marks(c: &Canvas, layout: &Layout, look: &Look, body: Rect) -> Result<()> {
    let color = layout.notice.color();
    let mark = layout.mark.moved(point(body.x, body.y));
    let (at, size) = (mark.center(), mark.w);
    match &layout.notice {
        Notice::Works { .. } => icons::wave(c, at, size, look.phase * motion::WAVE, color)?,
        Notice::Ready(_) | Notice::Done(_) => icons::check(c, at, size * t::CHECK, color)?,
        Notice::Human => icons::person(c, at, size * t::PERSON, color)?,
        Notice::Interrupted => icons::search_ring(c, at, size * t::RING, look.phase * motion::SEARCH, color)?,
        Notice::Sends(_) | Notice::Comes(_) => match look.part {
            Some(part) => icons::ring(c, at, size * t::RING, part, color)?,
            None => icons::search_ring(c, at, size * t::RING, look.phase * motion::SENDS, color)?,
        },
        Notice::Missing(_) => c.dot(at, size * t::DOT, color)?,
        Notice::Offers => icons::cards(c, at, size, color)?,
        Notice::Film(_) => icons::film(c, at, size, color)?,
        Notice::Asks { .. } => {
            c.dot(at, size / 2.0, color)?;
            c.text("?", &t::ASKS.at(size / t::ASKS_IN, BLACK).centered(), mark)?;
        }
    }
    for (press, text, at) in &layout.buttons {
        button(c, look, layout, *press, text, at.moved(point(body.right(), body.y)))?;
    }
    Ok(())
}

fn button(c: &Canvas, look: &Look, layout: &Layout, press: Press, text: &str, at: Rect) -> Result<()> {
    let strong = press == Press::Yes;
    let light = match (look.pressed == Some(press), look.hover == Some(press)) {
        (true, _) => t::PRESSED,
        (_, true) => t::HOVER,
        _ => 0.0,
    };
    let ground = match press {
        Press::Yes => layout.notice.color().mix(WHITE, light * t::YES_LIGHT),
        Press::Resume | Press::Fetch => layout.notice.color().mix(WHITE, t::TINTED_WHITER).alpha(t::TINTED + light * t::TINTED_LIGHT),
        _ => WHITE.alpha(t::PLAIN + light),
    };
    c.fill(&rounded(at, at.h / 2.0), ground)?;
    match press {
        Press::Pause => return icons::pause(c, at.center(), at.h * t::PAUSE, WHITE),
        Press::Stop => return icons::cross(c, at.center(), at.h * t::CROSS, WHITE),
        _ => {}
    }
    let (font, high) = if matches!(layout.notice, Notice::Asks { .. }) { (t::ANSWER_TEXT, t::ANSWER) } else { (t::BUTTON_TEXT, t::BUTTON) };
    c.text(text, &font.at(at.h / high, if strong { BLACK } else { WHITE }).centered(), at)
}
