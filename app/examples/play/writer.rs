// SPDX-License-Identifier: FSL-1.1-MIT
//! The other side of the shared memory: what the AirPlay part of MirrorHand does, written from the build plan alone.
//! It shares no constant with `src/frames.rs`, so that a misreading on one side shows up in the tests.

use std::sync::atomic::{Ordering, fence};

use windows::Win32::Foundation::{HANDLE, INVALID_HANDLE_VALUE};
use windows::Win32::System::Memory::{CreateFileMappingW, FILE_MAP_WRITE, MEMORY_MAPPED_VIEW_ADDRESS, MapViewOfFile, PAGE_READWRITE, UnmapViewOfFile};
use windows::Win32::System::Threading::{CreateEventW, ResetEvent, SetEvent};
use windows::core::{HSTRING, Owned};

pub const WAITING: u32 = 0;
pub const RUNNING: u32 = 1;
pub const INTERRUPTED: u32 = 2;
pub const CONNECTING: u32 = 3;
pub const ASLEEP: u32 = 4;

pub struct Writer {
    _mapping: Owned<HANDLE>,
    view: MEMORY_MAPPED_VIEW_ADDRESS,
    slot_size: usize,
    bells: Option<[Owned<HANDLE>; 2]>,
    count: u64,
    changed: u32,
    /// False imitates a writer that does not compare its pictures.
    pub tells_changes: bool,
}

unsafe impl Send for Writer {}

impl Drop for Writer {
    fn drop(&mut self) {
        unsafe {
            let _ = UnmapViewOfFile(self.view);
        }
    }
}

impl Writer {
    pub fn create(name: &str, slot_size: usize, with_bells: bool) -> Writer {
        unsafe {
            let bytes = 4096 + 3 * slot_size;
            let mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, None, PAGE_READWRITE, 0, bytes as u32, &HSTRING::from(name)).unwrap();
            let view = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, 0);
            assert!(!view.Value.is_null());
            let bell = |i: u32| Owned::new(CreateEventW(None, true, false, &HSTRING::from(format!("{name}.{i}"))).unwrap());
            let bells = with_bells.then(|| [bell(0), bell(1)]);
            let writer = Writer { _mapping: Owned::new(mapping), view, slot_size, bells, count: 0, changed: 0, tells_changes: true };
            std::ptr::write_bytes(view.Value.cast::<u8>(), 0, 4096);
            writer.put(8, slot_size as u32);
            writer.put(56, std::process::id());
            writer.beat();
            writer.bytes(0, b"MHFRAME1");
            writer.header(|_| {});
            writer
        }
    }

    pub fn put<T>(&self, offset: usize, value: T) {
        unsafe { self.view.Value.cast::<u8>().add(offset).cast::<T>().write_volatile(value) };
    }

    pub fn bytes(&self, offset: usize, bytes: &[u8]) {
        unsafe { std::ptr::copy_nonoverlapping(bytes.as_ptr(), self.view.Value.cast::<u8>().add(offset), bytes.len()) };
    }

    pub fn beat(&self) {
        self.put(48, mirrorhand::clock::nanos());
    }

    /// The writer dies here if a test wants a header that stays half written.
    pub fn begin(&self) {
        let sequence: u32 = unsafe { self.view.Value.cast::<u8>().add(60).cast::<u32>().read_volatile() };
        self.put(60, sequence | 1);
        fence(Ordering::SeqCst);
    }

    fn header(&self, change: impl FnOnce(&Writer)) {
        self.begin();
        change(self);
        fence(Ordering::SeqCst);
        let odd: u32 = unsafe { self.view.Value.cast::<u8>().add(60).cast::<u32>().read_volatile() };
        let even = odd.wrapping_add(1);
        self.put(60, even);
        if let Some(bells) = &self.bells {
            let i = (even / 2 % 2) as usize;
            unsafe {
                ResetEvent(*bells[1 - i]).unwrap();
                SetEvent(*bells[i]).unwrap();
            }
        }
    }

    pub fn state(&self, state: u32) {
        self.header(|w| w.put(12, state));
    }

    pub fn device(&self, name: &str, model: &str, pin: &str) {
        self.header(|w| {
            for (offset, length, text) in [(64, 64, name), (128, 32, model), (160, 8, pin)] {
                let mut field = vec![0; length];
                let text = &text.as_bytes()[..text.len().min(length)];
                field[..text.len()].copy_from_slice(text);
                w.bytes(offset, &field);
            }
        });
    }

    /// Where the next picture is written. Its slot counts as empty until `finish`.
    pub fn start(&mut self) -> *mut u8 {
        self.count += 1;
        let slot = (self.count % 3) as usize;
        self.put(200 + slot * 8, 0u64);
        fence(Ordering::SeqCst);
        unsafe { self.view.Value.cast::<u8>().add(4096 + slot * self.slot_size) }
    }

    pub fn finish(&mut self, width: u32, height: u32, stride: u32, differs: bool) {
        let slot = (self.count % 3) as usize;
        fence(Ordering::SeqCst);
        self.put(200 + slot * 8, self.count);
        if differs && self.tells_changes {
            self.changed += 1;
        }
        self.header(|w| {
            for (offset, value) in [(12, RUNNING), (24, slot as u32), (28, width), (32, height), (36, stride), (168, w.changed)] {
                w.put(offset, value);
            }
            w.put(40, mirrorhand::clock::nanos());
            w.put(16, w.count);
        });
    }

    pub fn picture(&mut self, width: u32, height: u32, differs: bool, fill: impl Fn(u32, u32) -> [u8; 4]) {
        let target = self.start();
        let mut pixels = Vec::with_capacity((width * height * 4) as usize);
        for y in 0..height {
            (0..width).for_each(|x| pixels.extend(fill(x, y)));
        }
        unsafe { std::ptr::copy_nonoverlapping(pixels.as_ptr(), target, pixels.len()) };
        self.finish(width, height, width * 4, differs);
    }
}
