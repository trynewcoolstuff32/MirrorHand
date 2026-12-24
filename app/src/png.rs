// SPDX-License-Identifier: FSL-1.1-MIT
//! PNG files through the codecs that Windows brings along.

use std::path::Path;

use windows::Win32::Foundation::{GENERIC_READ, GENERIC_WRITE};
use windows::Win32::Graphics::Imaging::{
    CLSID_WICImagingFactory, GUID_ContainerFormatPng, GUID_WICPixelFormat32bppBGRA, GUID_WICPixelFormat32bppPBGRA, IWICImagingFactory, WICBitmapDitherTypeNone,
    WICBitmapEncoderNoCache, WICBitmapPaletteTypeCustom, WICConvertBitmapSource, WICDecodeMetadataCacheOnDemand,
};
use windows::core::{HSTRING, Result, create_instance, init_mta};

/// Width, height and pixels as BGRA with premultiplied alpha.
pub struct Pixels {
    pub width: u32,
    pub height: u32,
    pub data: Vec<u8>,
}

fn factory() -> Result<IWICImagingFactory> {
    init_mta()?;
    create_instance(&CLSID_WICImagingFactory)
}

pub fn load(path: &Path) -> Result<Pixels> {
    unsafe {
        let decoder = factory()?.CreateDecoderFromFilename(&HSTRING::from(path), None, GENERIC_READ, WICDecodeMetadataCacheOnDemand)?;
        let picture = WICConvertBitmapSource(&GUID_WICPixelFormat32bppPBGRA, &decoder.GetFrame(0)?)?;
        let (mut width, mut height) = (0, 0);
        picture.GetSize(&mut width, &mut height)?;
        let mut data = vec![0; width as usize * height as usize * 4];
        picture.CopyPixels(std::ptr::null(), width * 4, &mut data)?;
        Ok(Pixels { width, height, data })
    }
}

pub fn save(path: &Path, pixels: &Pixels) -> Result<()> {
    unsafe {
        let factory = factory()?;
        let row = pixels.width * 4;
        let source = factory.CreateBitmapFromMemory(pixels.width, pixels.height, &GUID_WICPixelFormat32bppPBGRA, row, &pixels.data)?;
        let straight = factory.CreateFormatConverter()?; // PNG stores colours that are not multiplied by their opacity
        straight.Initialize(&source, &GUID_WICPixelFormat32bppBGRA, WICBitmapDitherTypeNone, None, 0.0, WICBitmapPaletteTypeCustom)?;
        let stream = factory.CreateStream()?;
        stream.InitializeFromFilename(&HSTRING::from(path), GENERIC_WRITE.0)?;
        let encoder = factory.CreateEncoder(&GUID_ContainerFormatPng, std::ptr::null())?;
        encoder.Initialize(&stream, WICBitmapEncoderNoCache)?;
        let mut frame = None;
        encoder.CreateNewFrame(&mut frame, std::ptr::null_mut())?;
        let frame = frame.unwrap();
        frame.Initialize(None)?;
        frame.SetSize(pixels.width, pixels.height)?;
        frame.WriteSource(&straight, std::ptr::null())?;
        frame.Commit()?;
        encoder.Commit()
    }
}
