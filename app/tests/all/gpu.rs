// SPDX-License-Identifier: FSL-1.1-MIT
//! A graphics device that is really lost. It belongs to the software renderer of Windows and to this test alone, so the
//! graphics card of this PC notices nothing.

use windows::Win32::Graphics::Direct3D::D3D_FEATURE_LEVEL_11_0;
use windows::Win32::Graphics::Direct3D11::D3D11_CREATE_DEVICE_BGRA_SUPPORT;
use windows::Win32::Graphics::Direct3D11on12::D3D11On12CreateDevice;
use windows::Win32::Graphics::Direct3D12::{D3D12_COMMAND_QUEUE_DESC, D3D12CreateDevice, ID3D12CommandQueue, ID3D12Device5};
use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory2, DXGI_CREATE_FACTORY_FLAGS, DXGI_ERROR_DEVICE_REMOVED, IDXGIAdapter, IDXGIFactory4};
use windows::core::Interface;

use crate::desk::Desk;
use mirrorhand::canvas::Canvas;
use mirrorhand::gpu::Gpu;
use mirrorhand::phone::Picture;
use mirrorhand::text::Lettering;

/// A device, and the hand that can take it away.
fn device() -> (Gpu, ID3D12Device5) {
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS::default()).unwrap();
        let software: IDXGIAdapter = factory.EnumWarpAdapter().unwrap();
        let mut below: Option<ID3D12Device5> = None;
        D3D12CreateDevice(&software, D3D_FEATURE_LEVEL_11_0, &mut below).unwrap();
        let below = below.unwrap();
        let queue: ID3D12CommandQueue = below.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC::default()).unwrap();
        let (mut device, mut context) = (None, None);
        let (flags, queues) = (D3D11_CREATE_DEVICE_BGRA_SUPPORT.0, [Some(queue.cast().unwrap())]);
        D3D11On12CreateDevice(&below, flags, Some(&[D3D_FEATURE_LEVEL_11_0]), Some(&queues), 0, Some(&mut device), Some(&mut context), None).unwrap();
        (Gpu::over(device.unwrap(), context.unwrap()).unwrap(), below)
    }
}

fn upload(picture: &mut Picture, gpu: &Gpu, size: (u32, u32)) -> windows::core::Result<bool> {
    let pixels = vec![120u8; (size.0 * size.1 * 4) as usize];
    unsafe { picture.upload(gpu, size, size.0 * 4, pixels.as_ptr(), || true) }
}

#[test]
fn a_lost_graphics_card_is_an_error_everywhere_and_never_the_end() {
    let mut desk = Desk::ready(1.0);
    desk.point_at_bar();
    let sheets = desk.app.sheets(desk.now);
    assert!(sheets.len() >= 3, "phone, shadow and bar");
    let letters = Lettering::new().unwrap();
    let (gpu, below) = device();
    let canvas = Canvas::new(gpu, letters.clone()).unwrap();
    let mut picture = Picture::default();
    assert!(upload(&mut picture, &canvas.gpu, (500, 1082)).unwrap());
    let targets: Vec<_> = sheets.iter().map(|s| canvas.gpu.off_screen(s.place.w as u32, s.place.h as u32).unwrap()).collect();
    let draw = |canvas: &Canvas, picture: &Picture, i: usize| canvas.paint(&targets[i].bitmap, |c| sheets[i].look.draw(c, picture));
    for i in 0..sheets.len() {
        draw(&canvas, &picture, i).unwrap();
        assert!(targets[i].read(&canvas.gpu).unwrap().iter().any(|b| *b != 0), "it can draw {:?}", sheets[i].kind);
    }
    canvas.gpu.works().unwrap();

    unsafe { below.RemoveDevice() };

    assert_eq!(canvas.gpu.works().unwrap_err().code(), DXGI_ERROR_DEVICE_REMOVED, "a picture that stands still learns of it as well");
    // What each of these says does not matter as long as the program goes on. Those that need new memory have to fail.
    let _ = upload(&mut picture, &canvas.gpu, (500, 1082));
    assert!(upload(&mut picture, &canvas.gpu, (640, 480)).is_err());
    assert!(canvas.gpu.off_screen(64, 64).is_err());
    for (i, target) in targets.iter().enumerate() {
        let _ = draw(&canvas, &picture, i);
        assert!(target.read(&canvas.gpu).is_err());
    }
    assert!(canvas.gpu.works().is_err(), "it does not come back by itself");

    // Everything built anew works at once, while the old one is still there.
    let new = Canvas::new(Gpu::new().unwrap(), letters).unwrap();
    let mut picture = Picture::default();
    assert!(upload(&mut picture, &new.gpu, (500, 1082)).unwrap());
    for sheet in &sheets {
        let target = new.gpu.off_screen(sheet.place.w as u32, sheet.place.h as u32).unwrap();
        new.paint(&target.bitmap, |c| sheet.look.draw(c, &picture)).unwrap();
    }
}
