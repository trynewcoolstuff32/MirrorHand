// SPDX-License-Identifier: FSL-1.1-MIT
//! Drawing helpers on Direct2D. Everything visible goes through here, into a window or into a picture nobody sees.

use windows::Win32::Graphics::Direct2D::Common::{
    D2D_RECT_F, D2D_SIZE_U, D2D1_ALPHA_MODE_PREMULTIPLIED, D2D1_BEZIER_SEGMENT, D2D1_COLOR_F, D2D1_COMPOSITE_MODE_SOURCE_OVER, D2D1_FIGURE_BEGIN_FILLED,
    D2D1_FIGURE_END_CLOSED, D2D1_FIGURE_END_OPEN, D2D1_GRADIENT_STOP, D2D1_PIXEL_FORMAT,
};
use windows::Win32::Graphics::Direct2D::{
    CLSID_D2D1GaussianBlur, D2D1_ANTIALIAS_MODE_PER_PRIMITIVE, D2D1_BITMAP_PROPERTIES1, D2D1_CAP_STYLE_ROUND, D2D1_DRAW_TEXT_OPTIONS_NO_SNAP, D2D1_ELLIPSE,
    D2D1_EXTEND_MODE_CLAMP, D2D1_GAMMA_2_2, D2D1_GAUSSIANBLUR_PROP_STANDARD_DEVIATION, D2D1_INTERPOLATION_MODE, D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC,
    D2D1_INTERPOLATION_MODE_LINEAR, D2D1_LAYER_OPTIONS1_NONE, D2D1_LAYER_PARAMETERS1, D2D1_LINE_JOIN_ROUND, D2D1_LINEAR_GRADIENT_BRUSH_PROPERTIES,
    D2D1_PROPERTY_TYPE_FLOAT, D2D1_STROKE_STYLE_PROPERTIES1, ID2D1Bitmap1, ID2D1Brush, ID2D1PathGeometry1, ID2D1SolidColorBrush, ID2D1StrokeStyle1,
};
use windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_B8G8R8A8_UNORM;
use windows::core::Result;
use windows_numerics::Matrix3x2;

use crate::geometry::{Path, Point, Rect, point};
use crate::gpu::Gpu;
use crate::png::Pixels;
use crate::text::{Lettering, Style};

/// Red, green, blue and opacity from 0 to 1, not premultiplied.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Color {
    pub r: f32,
    pub g: f32,
    pub b: f32,
    pub a: f32,
}

pub const fn rgb(hex: u32) -> Color {
    Color { r: (hex >> 16 & 255) as f32 / 255.0, g: (hex >> 8 & 255) as f32 / 255.0, b: (hex & 255) as f32 / 255.0, a: 1.0 }
}

impl Color {
    /// The same colour with its opacity multiplied by `a`.
    pub const fn alpha(self, a: f32) -> Color {
        Color { a: self.a * a, ..self }
    }

    pub fn mix(self, to: Color, t: f32) -> Color {
        let mix = |a: f32, b: f32| a + (b - a) * t;
        Color { r: mix(self.r, to.r), g: mix(self.g, to.g), b: mix(self.b, to.b), a: mix(self.a, to.a) }
    }

    fn d2d(self) -> D2D1_COLOR_F {
        D2D1_COLOR_F { r: self.r, g: self.g, b: self.b, a: self.a }
    }
}

pub struct Canvas {
    pub gpu: Gpu,
    pub letters: Lettering,
    round: ID2D1StrokeStyle1,
}

impl Canvas {
    pub fn new(gpu: Gpu, letters: Lettering) -> Result<Canvas> {
        let round = D2D1_STROKE_STYLE_PROPERTIES1 {
            startCap: D2D1_CAP_STYLE_ROUND,
            endCap: D2D1_CAP_STYLE_ROUND,
            lineJoin: D2D1_LINE_JOIN_ROUND,
            miterLimit: 1.0,
            ..Default::default()
        };
        let round = unsafe { gpu.factory.CreateStrokeStyle(&round, None)? };
        Ok(Canvas { gpu, letters, round })
    }

    /// Clears `target` and draws into it.
    pub fn paint(&self, target: &ID2D1Bitmap1, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
        let dc = &self.gpu.draw;
        unsafe {
            dc.SetTarget(target);
            dc.BeginDraw();
            dc.SetTransform(&Matrix3x2::identity());
            dc.Clear(None);
            let drawn = draw(self);
            let ended = dc.EndDraw(None, None);
            dc.SetTarget(None); // a swap chain cannot change its size while something points to its buffer
            drawn.and(ended)
        }
    }

    fn solid(&self, color: Color) -> Result<ID2D1SolidColorBrush> {
        unsafe { self.gpu.draw.CreateSolidColorBrush(&color.d2d(), None) }
    }

    fn geometry(&self, path: &Path) -> Result<ID2D1PathGeometry1> {
        self.geometry_of(path, false)
    }

    /// `outside`: everything except the path.
    fn geometry_of(&self, path: &Path, outside: bool) -> Result<ID2D1PathGeometry1> {
        unsafe {
            let geometry = self.gpu.factory.CreatePathGeometry()?;
            let sink = geometry.Open()?;
            if outside {
                // Areas covered twice count as empty.
                const FAR: f32 = 1e5;
                sink.BeginFigure(point(-FAR, -FAR), D2D1_FIGURE_BEGIN_FILLED);
                sink.AddLines(&[point(FAR, -FAR), point(FAR, FAR), point(-FAR, FAR)]);
                sink.EndFigure(D2D1_FIGURE_END_CLOSED);
            }
            sink.BeginFigure(path.start, D2D1_FIGURE_BEGIN_FILLED);
            let segments: Vec<_> = path.curves.iter().map(|c| D2D1_BEZIER_SEGMENT { point1: c[0], point2: c[1], point3: c[2] }).collect();
            sink.AddBeziers(&segments);
            sink.EndFigure(if path.closed { D2D1_FIGURE_END_CLOSED } else { D2D1_FIGURE_END_OPEN });
            sink.Close()?;
            Ok(geometry)
        }
    }

    pub fn fill(&self, path: &Path, color: Color) -> Result<()> {
        unsafe { self.gpu.draw.FillGeometry(&self.geometry(path)?, &self.solid(color)?, None) };
        Ok(())
    }

    /// Fills with colours that change from `from` to `to`.
    pub fn gradient(&self, path: &Path, from: (Point, Color), to: (Point, Color)) -> Result<()> {
        unsafe { self.gpu.draw.FillGeometry(&self.geometry(path)?, &self.gradient_brush(from, to)?, None) };
        Ok(())
    }

    fn gradient_brush(&self, from: (Point, Color), to: (Point, Color)) -> Result<ID2D1Brush> {
        let stops = [D2D1_GRADIENT_STOP { position: 0.0, color: from.1.d2d() }, D2D1_GRADIENT_STOP { position: 1.0, color: to.1.d2d() }];
        let line = D2D1_LINEAR_GRADIENT_BRUSH_PROPERTIES { startPoint: from.0, endPoint: to.0 };
        unsafe {
            // The render target's version, not the newer one of the device context with the same name.
            let target: &windows::Win32::Graphics::Direct2D::ID2D1RenderTarget = &self.gpu.draw;
            let stops = target.CreateGradientStopCollection(&stops, D2D1_GAMMA_2_2, D2D1_EXTEND_MODE_CLAMP)?;
            Ok(target.CreateLinearGradientBrush(&line, None, &stops)?.into())
        }
    }

    pub fn stroke(&self, path: &Path, width: f32, color: Color) -> Result<()> {
        unsafe { self.gpu.draw.DrawGeometry(&self.geometry(path)?, &self.solid(color)?, width, &self.round) };
        Ok(())
    }

    /// A line around a path whose colour changes from `from` to `to`: light falls on edges from above.
    pub fn stroke_gradient(&self, path: &Path, width: f32, from: (Point, Color), to: (Point, Color)) -> Result<()> {
        unsafe { self.gpu.draw.DrawGeometry(&self.geometry(path)?, &self.gradient_brush(from, to)?, width, &self.round) };
        Ok(())
    }

    pub fn dot(&self, center: Point, radius: f32, color: Color) -> Result<()> {
        unsafe { self.gpu.draw.FillEllipse(&D2D1_ELLIPSE { point: center, radiusX: radius, radiusY: radius }, &self.solid(color)?) };
        Ok(())
    }

    /// Draws a bitmap into another size.
    pub fn stretch(&self, bitmap: &ID2D1Bitmap1, to: Rect, mode: D2D1_INTERPOLATION_MODE) {
        unsafe { self.gpu.draw.DrawBitmap(bitmap, Some(&d2d_rect(to)), 1.0, mode, None, None) };
    }

    /// Draws pixels that were not made on the graphics card. For small ones: they go there every time.
    pub fn picture(&self, pixels: &Pixels, to: Rect) -> Result<()> {
        let size = D2D_SIZE_U { width: pixels.width, height: pixels.height };
        let format = D2D1_PIXEL_FORMAT { format: DXGI_FORMAT_B8G8R8A8_UNORM, alphaMode: D2D1_ALPHA_MODE_PREMULTIPLIED };
        let about = D2D1_BITMAP_PROPERTIES1 { pixelFormat: format, dpiX: 96.0, dpiY: 96.0, ..Default::default() };
        let bitmap = unsafe { self.gpu.draw.CreateBitmap(size, Some(pixels.data.as_ptr().cast()), pixels.width * 4, &about)? };
        self.stretch(&bitmap, to, D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC);
        Ok(())
    }

    /// Draws a group as one picture: with one opacity, cut to a path, scaled around a point.
    pub fn group(&self, group: Group, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
        if group.opacity <= 0.0 {
            return Ok(());
        }
        let dc = &self.gpu.draw;
        unsafe {
            let mut before = Matrix3x2::default();
            dc.GetTransform(&mut before);
            let mask = group.clip.map(|path| self.geometry_of(path, group.outside)).transpose()?;
            let mut layer = D2D1_LAYER_PARAMETERS1 {
                contentBounds: D2D_RECT_F { left: f32::MIN, top: f32::MIN, right: f32::MAX, bottom: f32::MAX },
                geometricMask: std::mem::ManuallyDrop::new(mask.map(Into::into)),
                maskAntialiasMode: D2D1_ANTIALIAS_MODE_PER_PRIMITIVE,
                maskTransform: Matrix3x2::identity(),
                opacity: group.opacity.min(1.0),
                layerOptions: D2D1_LAYER_OPTIONS1_NONE,
                ..Default::default()
            };
            dc.PushLayer(&layer, None);
            dc.SetTransform(&(Matrix3x2::scale_around(group.scale, group.scale, group.around) * before));
            let drawn = draw(self);
            dc.SetTransform(&before);
            dc.PopLayer();
            std::mem::ManuallyDrop::drop(&mut layer.geometricMask);
            drawn
        }
    }

    /// Draws a group in another place.
    pub fn moved(&self, by: Point, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
        self.turned(Matrix3x2::translation(by.x, by.y), draw)
    }

    /// Draws upside down, as water shows what stands on its shore at `y`.
    pub fn mirrored(&self, y: f32, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
        self.turned(Matrix3x2::scale_around(1.0, -1.0, point(0.0, y)), draw)
    }

    fn turned(&self, by: Matrix3x2, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
        let dc = &self.gpu.draw;
        let mut before = Matrix3x2::default();
        unsafe {
            dc.GetTransform(&mut before);
            dc.SetTransform(&(by * before));
            let drawn = draw(self);
            dc.SetTransform(&before);
            drawn
        }
    }

    /// Draws something out of focus. Shadows are filled shapes drawn this way.
    pub fn blurred(&self, sigma: f32, draw: impl FnOnce(&Canvas) -> Result<()>) -> Result<()> {
        if sigma <= 0.01 {
            return draw(self);
        }
        let dc = &self.gpu.draw;
        unsafe {
            let list = dc.CreateCommandList()?;
            let target = dc.GetTarget()?;
            let mut before = Matrix3x2::default();
            dc.GetTransform(&mut before);
            dc.SetTarget(&list);
            dc.SetTransform(&Matrix3x2::identity());
            let drawn = draw(self);
            dc.SetTarget(&target);
            dc.SetTransform(&before);
            drawn?;
            list.Close()?;
            let blur = dc.CreateEffect(&CLSID_D2D1GaussianBlur)?;
            blur.SetValue(D2D1_GAUSSIANBLUR_PROP_STANDARD_DEVIATION.0 as u32, D2D1_PROPERTY_TYPE_FLOAT, &sigma.to_ne_bytes())?;
            blur.SetInput(0, &list, true);
            dc.DrawImage(&blur.GetOutput()?, None, None, D2D1_INTERPOLATION_MODE_LINEAR, D2D1_COMPOSITE_MODE_SOURCE_OVER);
            Ok(())
        }
    }

    /// One line is centred vertically in `at` by its capitals; several lines begin at the top.
    pub fn text(&self, text: &str, style: &Style, at: Rect) -> Result<()> {
        let (layout, top) = self.letters.set(text, style, at)?;
        unsafe { self.gpu.draw.DrawTextLayout(point(at.x, top), &layout, &self.solid(style.color)?, D2D1_DRAW_TEXT_OPTIONS_NO_SNAP) };
        Ok(())
    }
}

/// How `Canvas::group` treats what is drawn inside it.
#[derive(Clone, Copy)]
pub struct Group<'a> {
    pub opacity: f32,
    pub clip: Option<&'a Path>,
    /// Keep what lies outside of `clip` instead of what lies inside.
    pub outside: bool,
    pub scale: f32,
    pub around: Point,
}

impl Default for Group<'_> {
    fn default() -> Self {
        Group { opacity: 1.0, clip: None, outside: false, scale: 1.0, around: Point::default() }
    }
}

fn d2d_rect(r: Rect) -> D2D_RECT_F {
    D2D_RECT_F { left: r.x, top: r.y, right: r.right(), bottom: r.bottom() }
}
