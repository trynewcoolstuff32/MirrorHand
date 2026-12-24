// SPDX-License-Identifier: FSL-1.1-MIT
//! The graphics device with everything that dies with it. After a loss it is thrown away and built anew.

use windows::Win32::Foundation::E_POINTER;
use windows::Win32::Graphics::Direct2D::Common::{D2D1_ALPHA_MODE, D2D1_ALPHA_MODE_PREMULTIPLIED, D2D1_PIXEL_FORMAT};
use windows::Win32::Graphics::Direct2D::{
    D2D1_BITMAP_OPTIONS, D2D1_BITMAP_OPTIONS_CANNOT_DRAW, D2D1_BITMAP_OPTIONS_TARGET, D2D1_BITMAP_PROPERTIES1, D2D1_DEVICE_CONTEXT_OPTIONS_NONE,
    D2D1_FACTORY_TYPE_SINGLE_THREADED, D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE, D2D1CreateFactory, ID2D1Bitmap1, ID2D1Device, ID2D1DeviceContext, ID2D1Factory1,
};
use windows::Win32::Graphics::Direct3D::{D3D_DRIVER_TYPE, D3D_DRIVER_TYPE_HARDWARE, D3D_DRIVER_TYPE_WARP, D3D_FEATURE_LEVEL_10_0, D3D_FEATURE_LEVEL_11_0};
use windows::Win32::Graphics::Direct3D11::{
    D3D11_BIND_RENDER_TARGET, D3D11_BIND_SHADER_RESOURCE, D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE,
    D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_DEFAULT, D3D11_USAGE_STAGING, D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
};
use windows::Win32::Graphics::Dxgi::Common::{DXGI_FORMAT, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{IDXGIDevice, IDXGISurface};
use windows::core::{Error, Interface, Result};

pub struct Gpu {
    pub device: ID3D11Device,
    pub context: ID3D11DeviceContext,
    pub factory: ID2D1Factory1,
    pub d2d: ID2D1Device,
    pub draw: ID2D1DeviceContext,
}

impl Gpu {
    /// The graphics card, or Windows' own software renderer where there is none (virtual machines, remote sessions).
    pub fn new() -> Result<Gpu> {
        Gpu::with(D3D_DRIVER_TYPE_HARDWARE).or_else(|_| Gpu::with(D3D_DRIVER_TYPE_WARP))
    }

    fn with(kind: D3D_DRIVER_TYPE) -> Result<Gpu> {
        unsafe {
            let (mut device, mut context) = (None, None);
            D3D11CreateDevice(
                None,
                kind,
                Default::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                Some(&[D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_10_0]),
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )?;
            Gpu::over(there(device)?, there(context)?)
        }
    }

    /// Everything else that is needed, for a device that exists already.
    pub fn over(device: ID3D11Device, context: ID3D11DeviceContext) -> Result<Gpu> {
        unsafe {
            let factory: ID2D1Factory1 = D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, None)?;
            let d2d = factory.CreateDevice(&device.cast::<IDXGIDevice>()?)?;
            let draw = d2d.CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE)?;
            draw.SetTextAntialiasMode(D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE); // the windows are transparent, ClearType needs opaque ones
            Ok(Gpu { device, context, factory, d2d, draw })
        }
    }

    /// An error once the device is lost: the graphics card was reset, got a new driver or was pulled out. A picture that
    /// stands still would never find out by itself.
    pub fn works(&self) -> Result<()> {
        unsafe { self.device.GetDeviceRemovedReason() }
    }

    pub fn texture(&self, width: u32, height: u32, format: DXGI_FORMAT) -> Result<ID3D11Texture2D> {
        let desc = D3D11_TEXTURE2D_DESC {
            Width: width,
            Height: height,
            MipLevels: 1,
            ArraySize: 1,
            Format: format,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            Usage: D3D11_USAGE_DEFAULT,
            BindFlags: (D3D11_BIND_RENDER_TARGET.0 | D3D11_BIND_SHADER_RESOURCE.0) as u32,
            ..Default::default()
        };
        let mut texture = None;
        unsafe { self.device.CreateTexture2D(&desc, None, Some(&mut texture))? };
        there(texture)
    }

    /// Wraps a texture for Direct2D without copying it.
    pub fn bitmap(&self, surface: &IDXGISurface, format: DXGI_FORMAT, alpha: D2D1_ALPHA_MODE, options: D2D1_BITMAP_OPTIONS) -> Result<ID2D1Bitmap1> {
        let properties = D2D1_BITMAP_PROPERTIES1 {
            pixelFormat: D2D1_PIXEL_FORMAT { format, alphaMode: alpha },
            dpiX: 96.0,
            dpiY: 96.0,
            bitmapOptions: options,
            ..Default::default()
        };
        unsafe { self.draw.CreateBitmapFromDxgiSurface(surface, Some(&properties)) }
    }

    /// A picture nobody sees: for tests, for `--render` and for what is drawn once and used often.
    pub fn off_screen(&self, width: u32, height: u32) -> Result<OffScreen> {
        let texture = self.texture(width.max(1), height.max(1), DXGI_FORMAT_B8G8R8A8_UNORM)?;
        let bitmap = self.bitmap(&texture.cast()?, DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED, D2D1_BITMAP_OPTIONS_TARGET)?;
        Ok(OffScreen { texture, bitmap, width: width.max(1), height: height.max(1) })
    }

    /// The view of a swap chain's back buffer that Direct2D draws into.
    pub fn target(&self, surface: &IDXGISurface) -> Result<ID2D1Bitmap1> {
        self.bitmap(surface, DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED, D2D1_BITMAP_OPTIONS_TARGET | D2D1_BITMAP_OPTIONS_CANNOT_DRAW)
    }
}

/// On a device that is just being lost, Windows has been known to report success and hand out nothing.
fn there<T>(made: Option<T>) -> Result<T> {
    made.ok_or_else(|| Error::from(E_POINTER))
}

pub struct OffScreen {
    pub texture: ID3D11Texture2D,
    pub bitmap: ID2D1Bitmap1,
    pub width: u32,
    pub height: u32,
}

impl OffScreen {
    /// The pixels as BGRA with premultiplied alpha, row by row without gaps.
    pub fn read(&self, gpu: &Gpu) -> Result<Vec<u8>> {
        unsafe {
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            self.texture.GetDesc(&mut desc);
            desc.Usage = D3D11_USAGE_STAGING;
            desc.BindFlags = 0;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            let mut copy = None;
            gpu.device.CreateTexture2D(&desc, None, Some(&mut copy))?;
            let copy = there(copy)?;
            gpu.context.CopyResource(&copy, &self.texture);
            let mut map = D3D11_MAPPED_SUBRESOURCE::default();
            gpu.context.Map(&copy, 0, D3D11_MAP_READ, 0, Some(&mut map))?;
            let row = self.width as usize * 4;
            let mut pixels = Vec::with_capacity(row * self.height as usize);
            for y in 0..self.height as usize {
                let line = (map.pData as *const u8).add(y * map.RowPitch as usize);
                pixels.extend_from_slice(std::slice::from_raw_parts(line, row));
            }
            gpu.context.Unmap(&copy, 0);
            Ok(pixels)
        }
    }
}
