// SPDX-License-Identifier: FSL-1.1-MIT
//! Typefaces: how texts look and how much room they take. Needs no graphics card, so that the logic can ask as well.

use windows::Win32::Graphics::DirectWrite::{
    DWRITE_FACTORY_TYPE_SHARED, DWRITE_FONT_AXIS_TAG_OPTICAL_SIZE, DWRITE_FONT_AXIS_TAG_WEIGHT, DWRITE_FONT_AXIS_VALUE, DWRITE_FONT_FAMILY_MODEL_TYPOGRAPHIC,
    DWRITE_LINE_METRICS, DWRITE_TEXT_ALIGNMENT_CENTER, DWRITE_TEXT_ALIGNMENT_LEADING, DWRITE_TEXT_METRICS, DWRITE_TEXT_RANGE, DWRITE_TRIMMING,
    DWRITE_TRIMMING_GRANULARITY_CHARACTER, DWRITE_WORD_WRAPPING_NO_WRAP, DWRITE_WORD_WRAPPING_WRAP, DWriteCreateFactory, IDWriteFactory6, IDWriteTextLayout1,
};
use windows::core::{BOOL, HSTRING, Interface, Result, w};

use crate::canvas::Color;
use crate::geometry::{Point, Rect, point};
use crate::theme::font;

/// Steps of a variable font.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Weight {
    Regular = font::REGULAR,
    Medium = font::MEDIUM,
    Semibold = font::SEMIBOLD,
    Bold = font::BOLD,
}

/// Size and weight of letters, as the design names them.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Font(pub f32, pub Weight);

impl Font {
    pub fn at(self, scale: f32, color: Color) -> Style {
        Style::new(self.0, scale, self.1, color)
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Align {
    Left,
    Center,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Style {
    /// As on a monitor with 100 % scaling.
    pub size: f32,
    pub scale: f32,
    pub weight: Weight,
    pub color: Color,
    pub align: Align,
    /// Break long texts into lines. Without it they stay on one line and end with «…» where the room ends.
    pub wrap: bool,
}

impl Style {
    pub fn new(size: f32, scale: f32, weight: Weight, color: Color) -> Style {
        Style { size, scale, weight, color, align: Align::Left, wrap: false }
    }

    pub fn centered(self) -> Style {
        Style { align: Align::Center, ..self }
    }

    pub fn wrapped(self) -> Style {
        Style { wrap: true, ..self }
    }
}

#[derive(Clone)]
pub struct Lettering {
    write: IDWriteFactory6,
    family: HSTRING,
}

impl Lettering {
    pub fn new() -> Result<Lettering> {
        let write: IDWriteFactory6 = unsafe { DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED)? };
        let family = family(&write)?;
        Ok(Lettering { write, family })
    }

    fn layout(&self, text: &str, style: &Style, width: f32) -> Result<IDWriteTextLayout1> {
        // Large letters are drawn finer and set tighter than small ones, as Apple does. That depends on the size a
        // person sees, not on the pixels of the monitor.
        let axes = [
            DWRITE_FONT_AXIS_VALUE { axisTag: DWRITE_FONT_AXIS_TAG_WEIGHT, value: style.weight as i32 as f32 },
            DWRITE_FONT_AXIS_VALUE { axisTag: DWRITE_FONT_AXIS_TAG_OPTICAL_SIZE, value: (style.size * font::OPTICAL).min(font::OPTICAL_MOST) },
        ];
        let size = style.size * style.scale;
        let tight = (style.size - font::TIGHT_FROM).clamp(0.0, font::TIGHT_OVER) * font::TIGHT * size;
        let units: Vec<u16> = text.encode_utf16().collect();
        unsafe {
            let write = &self.write;
            let format = write.CreateTextFormat(&self.family, None, &axes, size, w!(""))?;
            format.SetTextAlignment(if style.align == Align::Center { DWRITE_TEXT_ALIGNMENT_CENTER } else { DWRITE_TEXT_ALIGNMENT_LEADING })?;
            format.SetWordWrapping(if style.wrap { DWRITE_WORD_WRAPPING_WRAP } else { DWRITE_WORD_WRAPPING_NO_WRAP })?;
            let layout: IDWriteTextLayout1 = write.CreateTextLayout(&units, &format, width.max(0.0), f32::MAX)?.cast()?;
            layout.SetCharacterSpacing(0.0, tight, 0.0, DWRITE_TEXT_RANGE { startPosition: 0, length: units.len() as u32 })?;
            if !style.wrap {
                let sign = write.CreateEllipsisTrimmingSign(&format)?;
                layout.SetTrimming(&DWRITE_TRIMMING { granularity: DWRITE_TRIMMING_GRANULARITY_CHARACTER, ..Default::default() }, &sign)?;
            }
            Ok(layout)
        }
    }

    /// Width and height a text takes. `width` is where it breaks or ends with «…».
    pub fn measure(&self, text: &str, style: &Style, width: f32) -> Result<Point> {
        let layout = self.layout(text, &Style { align: Align::Left, ..*style }, width)?;
        let mut metrics = DWRITE_TEXT_METRICS::default();
        unsafe { layout.GetMetrics(&mut metrics)? };
        Ok(point(metrics.width.min(width), metrics.height))
    }

    /// As much of a text as fits into `height`, with «…» for the rest.
    pub fn shorten(&self, text: &str, style: &Style, width: f32, height: f32) -> Result<String> {
        let text = text.trim();
        let fits = |text: &str| Ok::<_, windows::core::Error>(self.measure(text, style, width)?.y <= height + 0.5);
        if fits(text)? {
            return Ok(text.to_owned());
        }
        let ends: Vec<usize> = text.char_indices().map(|c| c.0).collect();
        let cut = |n: usize| format!("{}…", text[..ends[n]].trim_end());
        let (mut least, mut most) = (0, ends.len() - 1);
        while least < most {
            let middle = (least + most).div_ceil(2);
            if fits(&cut(middle))? { least = middle } else { most = middle - 1 }
        }
        Ok(cut(least))
    }

    /// A text laid out for `at`, and where its top goes. One line is centred vertically by its capitals, several
    /// lines begin at the top.
    pub fn set(&self, text: &str, style: &Style, at: Rect) -> Result<(IDWriteTextLayout1, f32)> {
        let layout = self.layout(text, style, at.w)?;
        if style.wrap {
            return Ok((layout, at.y));
        }
        let mut line = [DWRITE_LINE_METRICS::default()];
        unsafe { layout.GetLineMetrics(Some(&mut line), &mut 0)? };
        // Centring the line box, as DirectWrite does, would put the text visibly too low next to icons.
        Ok((layout, at.center().y + font::CAPITAL * style.size * style.scale / 2.0 - line[0].baseline))
    }
}

/// Windows 11 brings a variable font; Windows 10 has only its predecessor with fixed weights.
fn family(write: &IDWriteFactory6) -> Result<HSTRING> {
    let wanted = HSTRING::from(font::FAMILY);
    let (mut index, mut exists) = (0, BOOL(0));
    unsafe {
        let fonts = write.GetSystemFontCollection(false, DWRITE_FONT_FAMILY_MODEL_TYPOGRAPHIC)?;
        fonts.FindFamilyName(&wanted, &mut index, &mut exists)?;
        Ok(if exists.as_bool() { wanted } else { HSTRING::from(font::FAMILY_BEFORE) })
    }
}
