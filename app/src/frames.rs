// SPDX-License-Identifier: FSL-1.1-MIT
//! Pictures from the shared memory that the AirPlay part fills. This side only reads.
//!
//! The writer is another program. It may not have started yet, may die in the middle of a sentence or come back and
//! count from 1 again, and nothing in the memory is taken for true before it has been checked.

use std::sync::atomic::{Ordering, fence};

use windows::Win32::Foundation::HANDLE;
use windows::Win32::System::Memory::{
    FILE_MAP_READ, MEMORY_BASIC_INFORMATION, MEMORY_MAPPED_VIEW_ADDRESS, MapViewOfFile, OpenFileMappingW, UnmapViewOfFile, VirtualQuery,
};
use windows::Win32::System::Threading::{OpenEventW, SYNCHRONIZATION_SYNCHRONIZE};
use windows::core::{HSTRING, Owned};

use crate::anim::Time;
use crate::{clock, png};

pub const NAME: &str = "Local\\MirrorHandFrames";

const MAGIC: &[u8; 8] = b"MHFRAME1";
const HEADER: usize = 4096;
/// The part of the header that is in use.
const USED: usize = 256;
const SLOTS: usize = 3;
/// Offsets in the header, as agreed in the build plan, section 4.1.
const SLOT_SIZE: usize = 8;
const STATE: usize = 12;
const COUNT: usize = 16;
const SLOT: usize = 24;
const WIDTH: usize = 28;
const HEIGHT: usize = 32;
const STRIDE: usize = 36;
const HEARTBEAT: usize = 48;
const WRITER: usize = 56;
const SEQUENCE: usize = 60;
const DEVICE_NAME: std::ops::Range<usize> = 64..128;
const MODEL: std::ops::Range<usize> = 128..160;
const PIN: std::ops::Range<usize> = 160..168;
const CHANGED: usize = 168;
const WANTS_PIN: usize = 172;
const SLOT_COUNTS: usize = 200;

const DEAD_AFTER: f64 = 3.0;
const TRY_AGAIN: f64 = 0.5;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Status {
    /// Nobody fills the memory.
    #[default]
    Missing,
    /// The receiver runs and waits for an iPhone.
    Waiting,
    /// An iPhone has chosen MirrorHand, the first picture is on its way.
    Connecting,
    /// The picture is live, however old it is: an iPhone on which nothing moves sends no pictures for minutes.
    Running,
    /// The connection broke. It often comes back by itself within 40 s.
    Interrupted,
    /// The iPhone is locked or its display is off. The last picture says nothing any more.
    Asleep,
}

/// Whether an iPhone wants the code.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Wanted {
    /// Those that were let in before do not ask again.
    #[default]
    No,
    /// None was let in yet, so the first one will ask, before it connects.
    Soon,
    Now,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Header {
    pub status: Status,
    pub count: u64,
    pub changed: u32,
    pub slot: usize,
    pub size: (u32, u32),
    pub stride: u32,
    pub name: String,
    /// Which kind of iPhone, for example `iPhone14,8`.
    pub model: String,
    pub pin: String,
    pub wants_pin: Wanted,
    /// The process that writes.
    pub writer: u32,
}

/// Reads the used part of the header. `None` if a picture in it could not lie where it claims to.
pub fn parse(bytes: &[u8; USED], slot_size: usize) -> Option<Header> {
    let number = |at: usize| u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap());
    let text = |range: std::ops::Range<usize>| {
        let bytes = &bytes[range];
        let end = bytes.iter().position(|b| *b == 0).unwrap_or(bytes.len());
        String::from_utf8_lossy(&bytes[..end]).chars().filter(|c| !c.is_control()).collect::<String>()
    };
    let long = |at: usize| u64::from_le_bytes(bytes[at..at + 8].try_into().unwrap());
    let status = match number(STATE) {
        1 if long(COUNT) > 0 => Status::Running,
        2 => Status::Interrupted,
        4 => Status::Asleep,
        1 | 3 => Status::Connecting,
        _ => Status::Waiting,
    };
    let pin = text(PIN);
    let header = Header {
        status,
        count: long(COUNT),
        changed: number(CHANGED),
        slot: number(SLOT) as usize,
        size: (number(WIDTH), number(HEIGHT)),
        stride: number(STRIDE),
        name: text(DEVICE_NAME),
        model: text(MODEL),
        writer: number(WRITER),
        wants_pin: [Wanted::No, Wanted::Soon, Wanted::Now].get(number(WANTS_PIN) as usize).copied().unwrap_or_default(),
        pin: if pin.bytes().all(|b| b.is_ascii_digit()) { pin } else { String::new() },
    };
    let (width, height) = header.size;
    let fits = header.slot < SLOTS
        && (16..=8192).contains(&width)
        && (16..=8192).contains(&height)
        && header.stride >= width * 4
        && header.stride as usize * height as usize <= slot_size;
    (header.count == 0 || fits).then_some(header)
}

struct Memory {
    _mapping: Owned<HANDLE>,
    view: MEMORY_MAPPED_VIEW_ADDRESS,
    slot_size: usize,
    /// Two events that the writer sets in turn, one per change. An old writer has none; then we look regularly.
    bells: Option<[Owned<HANDLE>; 2]>,
}

impl Drop for Memory {
    fn drop(&mut self) {
        unsafe {
            let _ = UnmapViewOfFile(self.view);
        }
    }
}

impl Memory {
    fn open(name: &str) -> Option<Memory> {
        unsafe {
            let mapping = Owned::new(OpenFileMappingW(FILE_MAP_READ.0, false, &HSTRING::from(name)).ok()?);
            let view = MapViewOfFile(*mapping, FILE_MAP_READ, 0, 0, 0);
            if view.Value.is_null() {
                return None;
            }
            let bell = |i: u32| Some(Owned::new(OpenEventW(SYNCHRONIZATION_SYNCHRONIZE, false, &HSTRING::from(format!("{name}.{i}"))).ok()?));
            let mut memory = Memory { _mapping: mapping, view, slot_size: 0, bells: None };
            memory.bells = bell(0).zip(bell(1)).map(|(a, b)| [a, b]);
            let mut region = MEMORY_BASIC_INFORMATION::default();
            VirtualQuery(Some(view.Value), &mut region, size_of_val(&region));
            let slot_size = if region.RegionSize >= HEADER { memory.u32(SLOT_SIZE) as usize } else { 0 };
            let whole = slot_size > 0 && slot_size.checked_mul(SLOTS).is_some_and(|n| n + HEADER <= region.RegionSize);
            memory.slot_size = slot_size;
            whole.then_some(memory)
        }
    }

    fn at(&self, offset: usize) -> *const u8 {
        unsafe { self.view.Value.cast::<u8>().add(offset) }
    }

    fn u32(&self, offset: usize) -> u32 {
        unsafe { self.at(offset).cast::<u32>().read_volatile() }
    }

    fn u64(&self, offset: usize) -> u64 {
        unsafe { self.at(offset).cast::<u64>().read_volatile() }
    }

    /// A snapshot of the header that the writer did not touch meanwhile, with its sequence number.
    fn snapshot(&self) -> Option<([u8; USED], u32)> {
        for _ in 0..200 {
            let before = self.u32(SEQUENCE);
            fence(Ordering::Acquire);
            let mut bytes = [0; USED];
            for (i, part) in bytes.as_chunks_mut::<8>().0.iter_mut().enumerate() {
                *part = self.u64(i * 8).to_le_bytes();
            }
            fence(Ordering::Acquire);
            if before.is_multiple_of(2) && self.u32(SEQUENCE) == before {
                return Some((bytes, before));
            }
            std::hint::spin_loop();
        }
        None
    }

    fn alive(&self) -> bool {
        self.u64(0).to_le_bytes() == *MAGIC && clock::nanos().abs_diff(self.u64(HEARTBEAT)) < (DEAD_AFTER * 1e9) as u64
    }
}

/// Pixels in the shared memory. They may change while they are copied; `whole` tells afterwards whether they did.
pub struct Pixels<'a> {
    pub size: (u32, u32),
    pub stride: u32,
    pub data: *const u8,
    pub whole: &'a dyn Fn() -> bool,
}

impl Pixels<'_> {
    /// All of it, for something that takes its time. What the writer leaves in place of the opacity does not count.
    pub fn copy(&self) -> png::Pixels {
        let ((width, height), line) = (self.size, self.size.0 as usize * 4);
        let mut data = vec![0; line * height as usize];
        for (y, to) in data.chunks_exact_mut(line).enumerate() {
            unsafe { std::ptr::copy_nonoverlapping(self.data.add(y * self.stride as usize), to.as_mut_ptr(), line) };
        }
        data.as_chunks_mut::<4>().0.iter_mut().for_each(|p| p[3] = 255);
        png::Pixels { width, height, data }
    }
}

pub struct Frames {
    name: String,
    memory: Option<Memory>,
    header: Header,
    sequence: u32,
    /// Number of the picture that was handed out last, and the number of its content.
    taken: (u64, u32),
    /// The last picture and room for the next. Used only if the writer does not tell whether pictures differ.
    copy: ((u32, u32), Vec<u8>),
    room: Vec<u8>,
    next_try: Time,
    polled: Time,
    forgive_until: Time,
    moved: Time,
    quiet_until: Time,
}

impl Frames {
    pub fn new(name: &str) -> Frames {
        Frames {
            name: name.to_owned(),
            memory: None,
            header: Header::default(),
            sequence: 1,
            taken: (0, 0),
            copy: ((0, 0), Vec::new()),
            room: Vec::new(),
            next_try: 0.0,
            polled: 0.0,
            forgive_until: 0.0,
            moved: 0.0,
            quiet_until: 0.0,
        }
    }

    pub fn header(&self) -> &Header {
        &self.header
    }

    /// Looks at the header. True if anything in it is new.
    pub fn poll(&mut self, now: Time) -> bool {
        // After sleep the heartbeat is old for a moment although the writer is well.
        if now - self.polled > 2.0 && self.polled > 0.0 {
            self.forgive_until = now + DEAD_AFTER;
        }
        self.polled = now;
        if self.memory.is_none() && now >= self.next_try {
            self.next_try = now + TRY_AGAIN;
            self.memory = Memory::open(&self.name).filter(Memory::alive);
            (self.sequence, self.taken) = (1, (0, 0)); // a new writer counts from 1 again
        }
        let Some(memory) = &self.memory else { return self.lost() };
        if !memory.alive() && now >= self.forgive_until {
            self.memory = None;
            self.next_try = now + TRY_AGAIN;
            return self.lost();
        }
        let Some((bytes, sequence)) = memory.snapshot() else { return false };
        if sequence == self.sequence {
            return false;
        }
        self.sequence = sequence;
        let Some(header) = parse(&bytes, memory.slot_size) else { return false };
        if header.count < self.taken.0 || header.writer != self.header.writer {
            self.taken = (0, 0);
        }
        let new = header != self.header;
        self.header = header;
        new
    }

    fn lost(&mut self) -> bool {
        std::mem::take(&mut self.header) != self.header
    }

    /// Hands out the newest picture if it looks different from the one handed out before. `take` copies the pixels
    /// and returns what `whole` said after that. A picture that was overwritten meanwhile is left for the next call.
    pub fn picture<E>(&mut self, now: Time, take: impl FnOnce(Pixels) -> Result<bool, E>) -> Result<bool, E> {
        let Header { count, changed, slot, size, stride, .. } = self.header;
        let Some(memory) = &self.memory else { return Ok(false) };
        if count == 0 || count == self.taken.0 {
            return Ok(false);
        }
        if changed != 0 && changed == self.taken.1 {
            self.taken.0 = count;
            return Ok(false);
        }
        let data = memory.at(HEADER + slot * memory.slot_size);
        let whole = || {
            fence(Ordering::Acquire);
            memory.u64(SLOT_COUNTS + slot * 8) == count
        };
        if !whole() {
            return Ok(false);
        }
        let done = if changed == 0 {
            let bytes = stride as usize * size.1 as usize;
            self.room.clear();
            self.room.reserve(bytes);
            unsafe {
                std::ptr::copy_nonoverlapping(data, self.room.as_mut_ptr(), bytes);
                self.room.set_len(bytes);
            }
            if !whole() {
                return Ok(false);
            }
            if self.copy.0 == size && self.copy.1 == self.room {
                self.taken = (count, changed);
                return Ok(false);
            }
            std::mem::swap(&mut self.copy.1, &mut self.room);
            self.copy.0 = size;
            take(Pixels { size, stride, data: self.copy.1.as_ptr(), whole: &|| true })?
        } else {
            take(Pixels { size, stride, data, whole: &whole })?
        };
        if done {
            self.taken = (count, changed);
            self.moved = now;
        }
        Ok(done)
    }

    /// The last picture is needed once more, for example on a new graphics device.
    pub fn again(&mut self) {
        self.taken = (0, 0);
        self.copy.0 = (0, 0);
    }

    /// What to wait for: an event that is set by the next change (if the writer has events), and how many seconds
    /// may pass until the next `poll`.
    pub fn wait(&self, now: Time) -> (Option<HANDLE>, f64) {
        let Some(memory) = &self.memory else { return (None, (self.next_try - now).max(0.001)) };
        // Two changes between looking and waiting leave the bell silent, hence a limit in any case.
        match &memory.bells {
            Some(bells) if now >= self.quiet_until => (Some(*bells[((self.sequence / 2 + 1) % 2) as usize]), 0.25),
            Some(_) => (None, 0.02),
            None => (None, if now - self.moved < 1.0 { 0.004 } else { 0.015 }),
        }
    }

    /// The bell rang but nothing was new: a writer that forgets to reset it must not keep the processor busy.
    pub fn false_alarm(&mut self, now: Time) {
        self.quiet_until = now + 0.02;
    }
}
