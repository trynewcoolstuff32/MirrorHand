// SPDX-License-Identifier: FSL-1.1-MIT
//! Pictures on windows. Phone, shadow and stage go through DirectComposition, which exchanges them in one commit. Bar,
//! menus and card go through its successor Windows.UI.Composition: only that one shows the blurred desktop behind a
//! window.

use std::cell::Cell;

use windows::UI::Composition::Desktop::DesktopWindowTarget;
use windows::UI::Composition::{CompositionRoundedRectangleGeometry, Compositor, SpriteVisual};
use windows::Win32::Foundation::{HANDLE, HWND, WAIT_OBJECT_0};
use windows::Win32::Graphics::Direct2D::ID2D1Bitmap1;
use windows::Win32::Graphics::DirectComposition::{DCompositionCreateDevice2, IDCompositionDesktopDevice, IDCompositionTarget, IDCompositionVisual2};
use windows::Win32::Graphics::Dwm::{DWM_TIMING_INFO, DwmGetCompositionTimingInfo};
use windows::Win32::Graphics::Dxgi::Common::{DXGI_ALPHA_MODE_PREMULTIPLIED, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{
    DXGI_ERROR_DEVICE_REMOVED, DXGI_ERROR_WAS_STILL_DRAWING, DXGI_PRESENT_DO_NOT_WAIT, DXGI_SWAP_CHAIN_DESC1,
    DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT, DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL, DXGI_USAGE_RENDER_TARGET_OUTPUT, IDXGIDevice2, IDXGIFactory2,
    IDXGISwapChain2,
};
use windows::Win32::System::Threading::{CreateEventW, WaitForSingleObject};
use windows::Win32::System::WinRT::Composition::{ICompositorDesktopInterop, ICompositorInterop};
use windows::core::{Error, Interface, Owned, Result};
use windows_numerics::{Vector2, Vector3};

use super::layers::COUNT;
use crate::anim::Time;
use crate::app::{Kind, Look, Sheet};
use crate::canvas::Canvas;
use crate::geometry::Rect;
use crate::gpu::Gpu;
use crate::phone::Picture;
use crate::text::Lettering;
use crate::times;

/// If a monitor has not taken a picture for so long, it is off. The next one is drawn all the same.
pub const PATIENCE: Time = 0.1;

/// While the iPhone sends pictures, the next one comes within this time, also if it is a little late.
const NEXT_PICTURE: Time = 0.020;

/// While glass fades it is told so often how much of it is there. Every time wakes this thread once more.
const FADE_STEP: Time = 0.007;

/// Where the graphics card can be lost.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    Look,
    Build,
    Window,
    Upload,
    Draw,
    Commit,
}

impl Step {
    pub const ALL: [Step; 6] = [Step::Look, Step::Build, Step::Window, Step::Upload, Step::Draw, Step::Commit];
}

thread_local! {
    /// How often each step shall still fail.
    static FAILS: Cell<[u8; Step::ALL.len()]> = const { Cell::new([0; Step::ALL.len()]) };
}

/// For tests: the graphics card is gone, and while everything is built anew it goes once more in this step.
pub fn lose(step: Step) {
    let mut fails = [0; Step::ALL.len()];
    fails[step as usize] = 1;
    fails[Step::Look as usize] = 1;
    FAILS.set(fails);
}

/// Nobody can take the real graphics card away for a test without disturbing everybody else at this PC. The finished
/// program contains nothing of this.
pub fn reach(step: Step) -> Result<()> {
    let mut fails = FAILS.get();
    if !cfg!(debug_assertions) || fails[step as usize] == 0 {
        return Ok(());
    }
    fails[step as usize] -= 1;
    FAILS.set(fails);
    Err(Error::from(DXGI_ERROR_DEVICE_REMOVED))
}

pub struct Graphics {
    pub canvas: Canvas,
    pub picture: Picture,
    device: IDXGIDevice2,
    factory: IDXGIFactory2,
    plain: IDCompositionDesktopDevice,
    glass: Compositor,
    surfaces: [Option<Surface>; COUNT],
    changed: bool,
    /// When the last new picture of the iPhone was drawn.
    picture_at: Time,
}

impl Graphics {
    /// The thread needs a `DispatcherQueue`, or Windows.UI.Composition refuses to work.
    pub fn new(letters: Lettering) -> Result<Graphics> {
        reach(Step::Build)?;
        let canvas = Canvas::new(Gpu::new()?, letters)?;
        let device: IDXGIDevice2 = canvas.gpu.device.cast()?;
        let factory = unsafe { device.GetAdapter()?.GetParent()? };
        let plain = unsafe { DCompositionCreateDevice2(&device)? };
        Ok(Graphics {
            canvas,
            picture: Picture::default(),
            device,
            factory,
            plain,
            glass: Compositor::new()?,
            surfaces: Default::default(),
            changed: false,
            picture_at: 0.0,
        })
    }

    /// An error once the graphics card is lost.
    pub fn works(&self) -> Result<()> {
        reach(Step::Look)?;
        self.canvas.gpu.works()
    }

    /// Brings a window up to date.
    ///
    /// Windows takes the last picture of each window once per refresh of the monitor, right after its beginning. So a new
    /// picture of the iPhone goes there at once and replaces one that still waits, or it would be seen a whole refresh
    /// later. All others wait until the one before was taken, or they would be drawn for nothing. And while pictures
    /// come, something small like the dot under the finger goes with the next one, unless something `animates`.
    pub fn paint(&mut self, window: HWND, sheet: &Sheet, animates: bool, now: Time) -> Result<()> {
        let size = (sheet.place.w as u32, sheet.place.h as u32);
        let mut surface = match self.surfaces[sheet.kind as usize].take() {
            Some(surface) => surface,
            None => self.surface(window, sheet.kind, size)?,
        };
        if !surface.chain.fits(size) {
            surface.chain = self.chain(sheet.kind, size)?;
            surface.drawn = None;
            surface.attached = false;
        }
        surface.wants = surface.drawn.as_ref() != Some(&sheet.look);
        let new = sheet.look.picture() != surface.drawn.as_ref().and_then(Look::picture);
        if new {
            self.picture_at = now;
        }
        let with_next = Some(self.picture_at + NEXT_PICTURE).filter(|t| sheet.look.picture().is_some() && !animates && now < *t);
        // What comes into sight needs its picture now.
        let at_once = new || surface.seen == 0.0 || !surface.attached;
        surface.held = with_next.filter(|_| surface.wants && !at_once);
        let takes = surface.chain.takes(now);
        let may = at_once || surface.held.is_none() && takes;
        if surface.wants && may && surface.chain.draw(&self.canvas, now, |c| sheet.look.draw(c, &self.picture))? {
            surface.drawn = Some(sheet.look.clone());
            surface.wants = false;
        }
        self.changed |= surface.show(&self.glass, sheet.seen, now)?;
        self.surfaces[sheet.kind as usize] = Some(surface);
        Ok(())
    }

    /// Nothing of this window is to be seen any more.
    pub fn clear(&mut self, kind: Kind, now: Time) -> Result<()> {
        if let Some(surface) = &mut self.surfaces[kind as usize] {
            (surface.wants, surface.held) = (false, None);
            self.changed |= surface.show(&self.glass, 0.0, now)?;
        }
        Ok(())
    }

    /// Whether something of a window is to be seen.
    pub fn shows(&self, kind: Kind) -> bool {
        self.surfaces[kind as usize].as_ref().is_some_and(|s| s.seen > 0.0)
    }

    /// Lets the windows that have come and gone since the last time change places in one picture of the monitor.
    pub fn commit(&mut self) -> Result<()> {
        if std::mem::take(&mut self.changed) {
            reach(Step::Commit)?;
            unsafe {
                // If the graphics card were still drawing the one that comes, there would be nothing for a moment.
                let done = Owned::new(CreateEventW(None, true, false, None)?);
                self.device.EnqueueSetEvent(*done)?;
                self.canvas.gpu.context.Flush();
                WaitForSingleObject(*done, 100);
                self.plain.Commit()?;
                self.plain.WaitForCommitCompletion()?;
            }
        }
        // Large, and needed only for moments.
        for kind in [Kind::Stage, Kind::Floor, Kind::Arrival, Kind::Card, Kind::Popup] {
            self.surfaces[kind as usize].take_if(|s| s.seen == 0.0);
        }
        Ok(())
    }

    /// Handles that Windows signals when the monitor has taken the last picture of a window. `all`: also of windows for
    /// which nothing new waits.
    pub fn busy(&self, all: bool) -> impl Iterator<Item = (usize, HANDLE)> {
        let surfaces = self.surfaces.iter().enumerate().filter_map(|(i, s)| Some((i, s.as_ref()?)));
        // With `times`, all of them, to know when each picture was taken.
        let all = all || cfg!(feature = "times");
        surfaces.filter(move |(_, s)| s.chain.waiting > 0 && (s.wants && s.held.is_none() || all && s.seen > 0.0)).map(|(i, s)| (i, *s.chain.waitable))
    }

    /// The wait for one of these handles has ended.
    pub fn taken(&mut self, index: usize) {
        if let Some(surface) = &mut self.surfaces[index] {
            surface.chain.taken();
        }
    }

    /// When something that is held back shall be drawn, if nothing comes before.
    pub fn held(&self) -> Option<Time> {
        self.surfaces.iter().flatten().filter_map(|s| s.held).reduce(Time::min)
    }

    fn surface(&self, window: HWND, kind: Kind, size: (u32, u32)) -> Result<Surface> {
        reach(Step::Window)?;
        let host = if kind.is_glass() { Host::Glass(Glass::new(&self.glass, window)?) } else { Host::plain(&self.plain, window)? };
        Ok(Surface { host, chain: self.chain(kind, size)?, drawn: None, attached: false, seen: 0.0, wants: false, held: None })
    }

    fn chain(&self, kind: Kind, size: (u32, u32)) -> Result<Chain> {
        Chain::new(&self.factory, &self.canvas.gpu, size, kind as u64)
    }
}

const STEP: u32 = 128;

/// The pictures of one window.
pub struct Chain {
    chain: IDXGISwapChain2,
    target: ID2D1Bitmap1,
    pub waitable: Owned<HANDLE>,
    /// How many pictures the monitor has not taken yet, or left out for a newer one.
    waiting: u32,
    since: Time,
    size: (u32, u32),
    /// Which window it belongs to, for `times`.
    number: u64,
}

impl Chain {
    pub fn new(factory: &IDXGIFactory2, gpu: &Gpu, size: (u32, u32), number: u64) -> Result<Chain> {
        // A little larger than needed, so that a window that grows does not need a new one with every step.
        let round = |n: u32| n.next_multiple_of(STEP).max(STEP);
        let desc = DXGI_SWAP_CHAIN_DESC1 {
            Width: round(size.0),
            Height: round(size.1),
            Format: DXGI_FORMAT_B8G8R8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            BufferUsage: DXGI_USAGE_RENDER_TARGET_OUTPUT,
            // One on the monitor, one that waits for it, and one to draw the next that replaces the waiting one.
            BufferCount: 3,
            SwapEffect: DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL,
            AlphaMode: DXGI_ALPHA_MODE_PREMULTIPLIED,
            Flags: DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT.0 as u32,
            ..Default::default()
        };
        unsafe {
            let chain: IDXGISwapChain2 = factory.CreateSwapChainForComposition(&gpu.device, &desc, None)?.cast()?;
            chain.SetMaximumFrameLatency(1)?;
            let waitable = Owned::new(chain.GetFrameLatencyWaitableObject());
            let target = gpu.target(&chain.GetBuffer(0)?)?;
            Ok(Chain { chain, target, waitable, waiting: 1, since: 0.0, size: (desc.Width, desc.Height), number })
        }
    }

    /// For `times`: when the monitor took this picture, and the beat in which it takes them.
    fn note_beat(&self) {
        times::mark("taken", self.number);
        if cfg!(feature = "times") {
            let mut beat = DWM_TIMING_INFO { cbSize: size_of::<DWM_TIMING_INFO>() as u32, ..Default::default() };
            if unsafe { DwmGetCompositionTimingInfo(HWND::default(), &mut beat) }.is_ok() {
                times::mark("beat", { beat.qpcVBlank } * 100);
                times::mark("period", { beat.qpcRefreshPeriod } * 100);
            }
        }
    }

    pub fn fits(&self, (w, h): (u32, u32)) -> bool {
        let fits = |have: u32, need: u32| (need..need.next_multiple_of(STEP) + 2 * STEP).contains(&have);
        fits(self.size.0, w) && fits(self.size.1, h)
    }

    pub fn taken(&mut self) {
        self.waiting = self.waiting.saturating_sub(1);
        self.note_beat();
    }

    pub fn takes(&mut self, now: Time) -> bool {
        while unsafe { WaitForSingleObject(*self.waitable, 0) } == WAIT_OBJECT_0 {
            self.taken();
        }
        if now - self.since > PATIENCE {
            self.waiting = 0;
        }
        self.waiting == 0
    }

    /// False if the last picture is still waiting for the monitor.
    pub fn draw(&mut self, canvas: &Canvas, now: Time, look: impl FnOnce(&Canvas) -> Result<()>) -> Result<bool> {
        reach(Step::Draw)?;
        times::mark("draws", self.number);
        canvas.paint(&self.target, look)?;
        times::mark("drawn", self.number);
        // 0 takes the place of one that still waits. But Windows then reports it as taken before it was, so it is no
        // beat to draw by.
        let refreshes = u32::from(self.waiting == 0);
        let shown = unsafe { self.chain.Present(refreshes, DXGI_PRESENT_DO_NOT_WAIT) };
        times::mark("presented", self.number);
        self.since = now;
        if shown == DXGI_ERROR_WAS_STILL_DRAWING {
            times::mark("refused", self.number);
            self.waiting = self.waiting.max(1);
            return Ok(false);
        }
        self.waiting += 1;
        shown.ok().map(|()| true)
    }
}

struct Surface {
    host: Host,
    chain: Chain,
    drawn: Option<Look>,
    /// The host knows this chain.
    attached: bool,
    seen: f32,
    /// Something new waits until the monitor has taken the last picture, or until this time.
    wants: bool,
    held: Option<Time>,
}

impl Surface {
    /// Shows as much as `seen` says. True if that needs a commit.
    fn show(&mut self, compositor: &Compositor, seen: f32, now: Time) -> Result<bool> {
        let was = std::mem::replace(&mut self.seen, seen);
        match &self.host {
            Host::Plain { visual, .. } => {
                let there = seen > 0.0;
                if there == (was > 0.0) && (self.attached || !there) {
                    return Ok(false);
                }
                unsafe { if there { visual.SetContent(&self.chain.chain)? } else { visual.SetContent(None)? } };
                self.attached = there;
                Ok(true)
            }
            Host::Glass(glass) => {
                if !self.attached {
                    glass.attach(compositor, &self.chain)?;
                    self.attached = true;
                }
                // Half a pixel inside of the bright line at the edge, so that nothing shines out beside it.
                let shine = self.drawn.as_ref().and_then(Look::glass).map(|(place, radius)| (place.inset(0.5), radius));
                self.held = glass.show(shine, seen, now)?.into_iter().chain(self.held).reduce(Time::min);
                Ok(false)
            }
        }
    }
}

/// What connects a swap chain with a window.
enum Host {
    Plain { visual: IDCompositionVisual2, _target: IDCompositionTarget },
    Glass(Glass),
}

impl Host {
    fn plain(device: &IDCompositionDesktopDevice, window: HWND) -> Result<Host> {
        unsafe {
            let target = device.CreateTargetForHwnd(window, true)?;
            let visual = device.CreateVisual()?;
            target.SetRoot(&visual)?;
            Ok(Host::Plain { visual, _target: target })
        }
    }
}

/// The blurred desktop with rounded corners, and in front of it what the app draws.
pub struct Glass {
    image: SpriteVisual,
    blur: SpriteVisual,
    shape: CompositionRoundedRectangleGeometry,
    /// What it was told last: how much of it is there, and where the desktop shines through.
    told: Cell<Option<(Shine, Time)>>,
    _target: DesktopWindowTarget,
}

type Shine = (f32, Option<(Rect, f32)>);

impl Glass {
    pub fn new(compositor: &Compositor, window: HWND) -> Result<Glass> {
        let target = unsafe { compositor.cast::<ICompositorDesktopInterop>()?.CreateDesktopWindowTarget(window, true)? };
        let whole = compositor.CreateContainerVisual()?;
        let blur = compositor.CreateSpriteVisual()?;
        blur.SetBrush(&compositor.CreateHostBackdropBrush()?)?;
        let shape = compositor.CreateRoundedRectangleGeometry()?;
        blur.SetClip(&compositor.CreateGeometricClipWithGeometry(&shape)?)?;
        let image = compositor.CreateSpriteVisual()?;
        let children = whole.Children()?;
        children.InsertAtTop(&blur)?;
        children.InsertAtTop(&image)?;
        target.SetRoot(&whole)?;
        Ok(Glass { image, blur, shape, told: Cell::default(), _target: target })
    }

    pub fn attach(&self, compositor: &Compositor, chain: &Chain) -> Result<()> {
        let surface = unsafe { compositor.cast::<ICompositorInterop>()?.CreateCompositionSurfaceForSwapChain(&chain.chain)? };
        self.image.SetBrush(&compositor.CreateSurfaceBrushWithSurface(&surface)?)?;
        self.image.SetSize(Vector2 { x: chain.size.0 as f32, y: chain.size.1 as f32 })
    }

    /// Whatever it is told, even the same again, wakes this thread once more, and that would never end. So it hears only
    /// what is new, and while it fades not too often. Then this returns when it wants to be asked again.
    pub fn show(&self, shine: Option<(Rect, f32)>, seen: f32, now: Time) -> Result<Option<Time>> {
        let shine = (seen, shine);
        if let Some((told, at)) = self.told.get() {
            if told == shine {
                return Ok(None);
            }
            if told.1 == shine.1 && now < at + FADE_STEP {
                return Ok(Some(at + FADE_STEP));
            }
        }
        self.told.set(Some((shine, now)));
        // Both fade by themselves. In a group that fades as a whole there would be no desktop to blur.
        self.image.SetOpacity(seen)?;
        let Some((place, radius)) = shine.1 else {
            self.blur.SetOpacity(0.0)?;
            return Ok(None);
        };
        let size = Vector2 { x: place.w, y: place.h };
        self.blur.SetOffset(Vector3 { x: place.x, y: place.y, z: 0.0 })?;
        self.blur.SetSize(size)?;
        self.shape.SetSize(size)?;
        self.shape.SetCornerRadius(Vector2 { x: radius, y: radius })?;
        self.blur.SetOpacity(seen)?;
        Ok(None)
    }
}
