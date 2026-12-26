// SPDX-License-Identifier: FSL-1.1-MIT
//! The iPhone as an object: its picture with continuous corners, a fine bright edge and a shadow. No case is drawn
//! around it.
//!
//! Sizes come from the design picture. `unit` says how many pixels one of its units is.

use windows::Win32::Graphics::Direct2D::Common::D2D1_ALPHA_MODE_IGNORE;
use windows::Win32::Graphics::Direct2D::{D2D1_BITMAP_OPTIONS_NONE, D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC, ID2D1Bitmap1};
use windows::Win32::Graphics::Direct3D11::ID3D11Texture2D;
use windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_B8G8R8A8_UNORM;
use windows::core::{Interface, Result};

use crate::canvas::{Canvas, Group};
use crate::geometry::{Point, Rect, point, rect, rounded};
use crate::gpu::Gpu;
use crate::theme::BLACK;
use crate::theme::ai;
use crate::theme::phone as t;
use crate::touch::{Spot, spot};

/// A finger that lands this close beside the picture meant its edge. Swipes from the edge begin there.
pub const MARGIN: f32 = 24.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Phone {
    pub screen: Rect,
    pub unit: f32,
    /// Tall enough to have a cut-out at the top instead of a home button.
    pub tall: bool,
}

impl Phone {
    /// In whole pixels with the top left corner at 0, 0. `picture` is the size of the mirrored picture.
    pub fn new(picture: (u32, u32), unit: f32) -> Phone {
        let (w, h) = Phone::screen_size(picture, unit);
        Phone { screen: rect(0.0, 0.0, w.round(), h.round()), unit, tall: is_tall(picture) }
    }

    fn screen_size((w, h): (u32, u32), unit: f32) -> (f32, f32) {
        let (w, h) = (w.max(1) as f32, h.max(1) as f32);
        let short = t::SCREEN * unit;
        (short * w / w.min(h), short * h / w.min(h))
    }

    /// What `mixed` needs to change one phone into another.
    pub fn numbers(&self) -> [f32; 5] {
        [self.screen.x, self.screen.y, self.screen.w, self.screen.h, self.unit]
    }

    /// A phone on its way from one place or shape to another. With the numbers of a resting one it is that one.
    pub fn mixed([x, y, w, h, unit]: [f32; 5], tall: bool) -> Phone {
        Phone { screen: rect(x, y, w, h), unit, tall }
    }

    /// Larger or smaller around its middle.
    pub fn scaled(self, by: f32) -> Phone {
        Phone { screen: Rect::around(self.screen.center(), self.screen.w * by, self.screen.h * by), unit: self.unit * by, tall: self.tall }
    }

    /// Where on the picture a point lies. Beyond its edges the numbers go on below 0 and above 1.
    pub fn spot(&self, at: Point) -> Spot {
        spot((at.x - self.screen.x) / self.screen.w, (at.y - self.screen.y) / self.screen.h)
    }

    /// What a hand means that comes down at `at`. `scale` is the monitor's scaling.
    pub fn zone(&self, at: Point, scale: f32) -> Zone {
        let s = self.screen;
        // How far outside, and on which side.
        let beyond = |v: f32, from: f32, to: f32| if v < from { v - from } else { (v - to).max(0.0) };
        let (dx, dy) = (beyond(at.x, s.x, s.right()), beyond(at.y, s.y, s.bottom()));
        let margin = MARGIN * scale;
        if dx.abs() > margin || dy.abs() > margin {
            return Zone::Outside;
        }
        let right = at.x > s.center().x;
        let down = at.y > s.center().y;
        match (dx != 0.0, dy != 0.0) {
            (true, true) => Zone::Corner { right, down },
            (false, false) if self.beyond_corner(at) => Zone::Corner { right, down },
            (false, false) => Zone::Picture(self.nearest(at)),
            // The whole side counts, up to its end: the Control Center is pulled down from close to the corner.
            _ => Zone::Edge(self.nearest(at)),
        }
    }

    /// The place on the picture that lies closest to a point.
    pub fn nearest(&self, at: Point) -> Spot {
        let Spot { x, y } = self.spot(at);
        spot(x.clamp(0.0, 1.0), y.clamp(0.0, 1.0))
    }

    /// In the rectangle of the picture, but beside its round corner.
    fn beyond_corner(&self, at: Point) -> bool {
        let (r, s) = (self.corner(), self.screen);
        let (dx, dy) = (r - (at.x - s.x).min(s.right() - at.x), r - (at.y - s.y).min(s.bottom() - at.y));
        dx > 0.0 && dy > 0.0 && dx.hypot(dy) > r
    }

    /// Whether a place on the picture lies on the line at its lower edge that means Home. The line is 5 points high and
    /// 8 above the edge, of about 900, and the buttons of all apps stay above it.
    pub fn home_line(&self, at: Spot) -> bool {
        self.tall && self.portrait() && at.y >= 0.98 && (1.0 / 3.0..=2.0 / 3.0).contains(&at.x)
    }

    pub fn portrait(&self) -> bool {
        self.screen.h >= self.screen.w
    }

    pub fn corner(&self) -> f32 {
        if self.tall { t::CORNER * self.unit } else { t::CORNER_SQUARE * self.unit }
    }

    pub fn moved(self, by: Point) -> Phone {
        Phone { screen: self.screen.moved(by), ..self }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Zone {
    Picture(Spot),
    /// Beside the picture, with the nearest place on its edge.
    Edge(Spot),
    /// Where a hand takes the phone to make it larger or smaller.
    Corner {
        right: bool,
        down: bool,
    },
    Outside,
}

fn is_tall((w, h): (u32, u32)) -> bool {
    w.max(h) as f32 / w.min(h).max(1) as f32 > 1.9
}

pub fn shadow(canvas: &Canvas, phone: &Phone, strength: f32) -> Result<()> {
    let u = phone.unit;
    for shadow in t::SHADOWS {
        let path = rounded(phone.screen.moved(point(0.0, shadow.down * u)), phone.corner());
        canvas.blurred(shadow.blur * u, |c| c.fill(&path, t::SHADOW.alpha(shadow.dark * strength)))?;
    }
    Ok(())
}

/// The orange frame while an AI works. Nothing of it falls on the screen, so it hides nothing of the iPhone.
/// `there`: from 0 to 1. `breath`: how strong the glow is now; the line stays as it is.
pub fn working(canvas: &Canvas, phone: &Phone, there: f32, breath: f32) -> Result<()> {
    if there <= 0.0 {
        return Ok(());
    }
    let u = phone.unit;
    let line = (ai::LINE * u).max(ai::LEAST_LINE);
    let screen = rounded(phone.screen, phone.corner());
    let around = rounded(phone.screen.inset(-line / 2.0), phone.corner() + line / 2.0);
    canvas.group(Group { opacity: there, clip: Some(&screen), outside: true, ..Default::default() }, |c| {
        c.group(Group { opacity: breath, ..Default::default() }, |c| {
            c.blurred(ai::GLOW_BLUR * u, |c| c.stroke(&around, ai::GLOW * u, ai::GLOW_COLOR))?;
            c.blurred(ai::NEAR_BLUR * u, |c| c.stroke(&around, ai::NEAR * u, ai::NEAR_COLOR))
        })?;
        c.stroke(&around, line, ai::LINE_COLOR)
    })
}

/// What is behind the picture until it is there, a trace smaller, so that nothing dark shines out beside it.
pub fn ground(canvas: &Canvas, phone: &Phone) -> Result<()> {
    canvas.fill(&rounded(phone.screen.inset(0.5), phone.corner() - 0.5), t::GROUND)
}

/// The fine line where light catches the edge.
pub fn edge(canvas: &Canvas, phone: &Phone) -> Result<()> {
    let line = (t::LINE * phone.unit).max(1.0);
    canvas.stroke(&rounded(phone.screen.inset(line / 2.0), phone.corner() - line / 2.0), line, t::LINE_COLOR)
}

/// The mirrored picture on the graphics card.
#[derive(Default)]
pub struct Picture {
    shown: Option<Buffer>,
    /// The next picture goes here first. Only when it has arrived whole do the two change places.
    next: Option<Buffer>,
}

struct Buffer {
    texture: ID3D11Texture2D,
    bitmap: ID2D1Bitmap1,
    size: (u32, u32),
}

impl Picture {
    pub fn bitmap(&self) -> Option<&ID2D1Bitmap1> {
        self.shown.as_ref().map(|b| &b.bitmap)
    }

    /// Takes over pixels (BGRx). `whole` is asked after copying whether they changed in the meantime; if so, the
    /// picture before stays.
    ///
    /// # Safety
    /// `pixels` points to at least `stride` times height readable bytes.
    pub unsafe fn upload(&mut self, gpu: &Gpu, size: (u32, u32), stride: u32, pixels: *const u8, whole: impl FnOnce() -> bool) -> Result<bool> {
        if self.next.as_ref().is_none_or(|b| b.size != size) {
            let texture = gpu.texture(size.0, size.1, DXGI_FORMAT_B8G8R8A8_UNORM)?;
            let bitmap = gpu.bitmap(&texture.cast()?, DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_IGNORE, D2D1_BITMAP_OPTIONS_NONE)?;
            self.next = Some(Buffer { texture, bitmap, size });
        }
        let next = self.next.as_ref().unwrap();
        unsafe { gpu.context.UpdateSubresource(&next.texture, 0, None, pixels.cast(), stride, 0) };
        let whole = whole();
        if whole {
            std::mem::swap(&mut self.shown, &mut self.next);
        }
        Ok(whole)
    }

    /// The picture alone, without corners.
    pub fn stretch(&self, canvas: &Canvas, area: Rect) {
        if let Some(shown) = &self.shown {
            canvas.stretch(&shown.bitmap, cover(shown.size, area), D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC);
        }
    }

    /// Direct2D's best filter averages all source pixels a target pixel covers. Thin lines and text neither flicker
    /// nor show moiré, however much smaller the window is than the picture.
    ///
    /// `all`: nothing is cut off if the shapes differ, there is black around it instead.
    pub fn draw(&self, canvas: &Canvas, phone: &Phone, opacity: f32, all: bool) -> Result<()> {
        let cut = rounded(phone.screen, phone.corner());
        canvas.group(Group { opacity, clip: Some(&cut), ..Default::default() }, |c| {
            match &self.shown {
                Some(shown) if all => {
                    c.fill(&cut, BLACK)?;
                    c.stretch(&shown.bitmap, contained(shown.size, phone.screen), D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC);
                }
                _ => self.stretch(c, phone.screen),
            }
            Ok(())
        })
    }
}

/// Where a picture goes so that all of it is seen in the middle of `area`, without being distorted.
pub fn contained((w, h): (u32, u32), area: Rect) -> Rect {
    let (w, h) = (w.max(1) as f32, h.max(1) as f32);
    let scale = (area.w / w).min(area.h / h);
    Rect::around(area.center(), w * scale, h * scale)
}

/// Where the picture goes so that it fills `area` without being distorted. While the phone turns, the two have
/// different shapes; what stands out is cut off.
fn cover((w, h): (u32, u32), area: Rect) -> Rect {
    let (w, h) = (w as f32, h as f32);
    let scale = (area.w / w).max(area.h / h);
    // At rest the shapes differ by the rounding to whole pixels only. Then every line of the picture is shown.
    if (w * scale - area.w).abs() < 2.0 && (h * scale - area.h).abs() < 2.0 { area } else { Rect::around(area.center(), w * scale, h * scale) }
}
