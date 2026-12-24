// SPDX-License-Identifier: FSL-1.1-MIT
//! A menu in the material of the bar. Used by «…», later also by the symbol next to the clock.

use windows::core::Result;

use crate::canvas::{Canvas, Group};
use crate::geometry::{Point, Rect, point, rect, rounded};
use crate::icons;
use crate::text::Lettering;
use crate::theme::menu as t;
use crate::theme::{Surface, WHITE};

#[derive(Clone, Debug, PartialEq)]
pub enum Entry<T> {
    Choice { does: T, text: String, keys: String, checked: bool },
    Line,
}

impl<T> Entry<T> {
    pub fn new(does: T, text: &str, keys: &str) -> Entry<T> {
        Entry::Choice { does, text: text.into(), keys: keys.into(), checked: false }
    }
}

/// Two equal menus give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Menu<T> {
    pub sheet: Rect,
    entries: Vec<(Entry<T>, Rect)>,
    pub scale: f32,
    /// The highlighted entry.
    pub at: Option<usize>,
}

impl<T: Copy + PartialEq> Menu<T> {
    /// Hangs below `under`, to the left as far as needed, inside `area`. `touch`: rows for fingers.
    pub fn new(entries: Vec<Entry<T>>, under: Rect, area: Rect, scale: f32, touch: bool, letters: &Lettering) -> Result<Menu<T>> {
        let line = t::LINE * scale;
        let measure = |text: &str| Ok::<_, windows::core::Error>(letters.measure(text, &t::TEXT.at(scale, WHITE), f32::MAX)?.x);
        let (mut widest, mut keys_widest, mut besides, mut rows) = (0.0_f32, 0.0_f32, 2.0 * t::PADDING * scale, 0.0);
        for entry in &entries {
            if let Entry::Choice { text, keys, .. } = entry {
                (widest, keys_widest) = (widest.max(measure(text)?), keys_widest.max(measure(keys)?));
                rows += 1.0;
            } else {
                besides += line;
            }
        }
        // Rather lower rows than entries that nobody can reach.
        let row = (if touch { t::ROW_TOUCH } else { t::ROW } * scale).min((area.h - besides) / rows);
        let height = besides + rows * row;
        let width = (widest + keys_widest + (2.0 * t::PADDING + t::BEFORE + t::BETWEEN + t::AFTER) * scale).ceil();
        let x = (under.right() - width).clamp(area.x, (area.right() - width).max(area.x));
        // Above if there is no room below.
        let below = under.bottom() + t::GAP * scale;
        let y = if below + height > area.bottom() { (under.y - t::GAP * scale - height).max(area.y) } else { below };
        let sheet = rect(x, y, width, height).rounded();
        let mut y = sheet.y + t::PADDING * scale;
        let entries = entries
            .into_iter()
            .map(|entry| {
                let high = if entry == Entry::Line { line } else { row };
                let place = rect(sheet.x + t::PADDING * scale, y, sheet.w - 2.0 * t::PADDING * scale, high);
                y += high;
                (entry, place)
            })
            .collect();
        Ok(Menu { sheet, entries, scale, at: None })
    }

    /// The entry below a point.
    pub fn find(&self, at: Point) -> Option<usize> {
        self.entries.iter().position(|(entry, place)| *entry != Entry::Line && place.contains(at))
    }

    pub fn chosen(&self) -> Option<T> {
        match &self.entries.get(self.at?)?.0 {
            Entry::Choice { does, .. } => Some(*does),
            Entry::Line => None,
        }
    }

    /// The next entry for the arrow keys, past lines and around the ends.
    pub fn step(&mut self, down: bool) {
        let count = self.entries.len();
        let mut at = self.at.unwrap_or(if down { count - 1 } else { 0 });
        for _ in 0..count {
            at = (at + if down { 1 } else { count - 1 }) % count;
            if self.entries[at].0 != Entry::Line {
                break;
            }
        }
        self.at = Some(at);
    }

    /// The window: the sheet and room for its shadow.
    pub fn window(&self) -> Rect {
        self.sheet.inset(-(t::SHADOW_REACH * self.scale).ceil())
    }

    /// Texts and places of all entries, for screen readers.
    pub fn choices(&self) -> impl Iterator<Item = (T, &str, Rect)> {
        self.entries.iter().filter_map(|(entry, place)| match entry {
            Entry::Choice { does, text, .. } => Some((*does, text.as_str(), *place)),
            Entry::Line => None,
        })
    }
}

/// `origin` is where the window lies.
pub fn draw<T: Copy + PartialEq>(c: &Canvas, menu: &Menu<T>, origin: Point, surface: &Surface, glass: bool) -> Result<()> {
    let s = menu.scale;
    let back = point(-origin.x, -origin.y);
    let sheet = menu.sheet.moved(back);
    let shape = rounded(sheet, t::CORNER * s);
    // The shadow must not shine through the glass.
    c.group(Group { clip: Some(&shape), outside: true, ..Default::default() }, |c| {
        c.blurred(t::SHADOW.blur * s, |c| c.fill(&rounded(sheet.moved(point(0.0, t::SHADOW.down * s)), t::CORNER * s), surface.shadow.alpha(t::SHADOW.dark)))
    })?;
    c.fill(&shape, if glass { surface.sheet } else { surface.solid })?;
    let line = s.max(1.0);
    let rim = rounded(sheet.inset(line / 2.0), t::CORNER * s - line / 2.0);
    c.stroke_gradient(&rim, line, (point(0.0, sheet.y), surface.rim[0]), (point(0.0, sheet.bottom()), surface.rim[1]))?;
    for (i, (entry, place)) in menu.entries.iter().enumerate() {
        let place = place.moved(back);
        let Entry::Choice { text, keys, checked, .. } = entry else {
            let y = place.center().y.round();
            c.fill(&rounded(rect(place.x + t::LINE_SHORTER * s, y, place.w - 2.0 * t::LINE_SHORTER * s, line), 0.0), surface.ink.alpha(t::LINE_INK))?;
            continue;
        };
        let lit = menu.at == Some(i);
        if lit {
            c.fill(&rounded(place, t::LIT_CORNER * s), t::LIT)?;
        }
        let ink = if lit { t::LIT_INK } else { surface.ink };
        if *checked {
            icons::check(c, point(place.x + t::CHECK_AT * s, place.center().y), t::CHECK * s, ink)?;
        }
        let inside = rect(place.x + t::BEFORE * s, place.y, place.w - (t::BEFORE + t::AFTER) * s, place.h);
        c.text(text, &t::TEXT.at(s, ink), inside)?;
        let style = t::KEYS.at(s, ink.alpha(if lit { t::KEYS_INK_LIT } else { t::KEYS_INK }));
        let width = c.letters.measure(keys, &style, f32::MAX)?.x + 1.0;
        c.text(keys, &style, rect(inside.right() - width, inside.y, width, inside.h))?;
    }
    Ok(())
}
