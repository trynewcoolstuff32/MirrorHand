// SPDX-License-Identifier: FSL-1.1-MIT
//! The reader against a real shared memory, also with a writer that dies, restarts or writes nonsense.

use std::convert::Infallible;

use crate::writer::{ASLEEP, CONNECTING, INTERRUPTED, RUNNING, WAITING, Writer};
use mirrorhand::clock;
use mirrorhand::frames::{Frames, Status, Wanted};
use windows::Win32::Foundation::WAIT_OBJECT_0;
use windows::Win32::System::Threading::WaitForSingleObject;

const SLOT: usize = 1 << 20;

/// Every test has its own memory, so that they can run side by side.
fn name(test: &str) -> String {
    format!("Local\\MirrorHandTest-{}-{test}", std::process::id())
}

/// Takes the picture and returns its size and its first pixel.
fn take(frames: &mut Frames) -> Option<((u32, u32), [u8; 4])> {
    let mut seen = None;
    let done = frames
        .picture(clock::now(), |p| {
            let mut pixel = [0; 4];
            unsafe { std::ptr::copy_nonoverlapping(p.data, pixel.as_mut_ptr(), 4) };
            seen = Some((p.size, pixel));
            Ok::<_, Infallible>((p.whole)())
        })
        .unwrap();
    if done { seen } else { None }
}

fn gray(value: u8) -> impl Fn(u32, u32) -> [u8; 4] {
    move |_, _| [value, value, value, 0]
}

#[test]
fn nobody_there_yet_and_then_a_writer_appears() {
    let name = name("appears");
    let mut frames = Frames::new(&name);
    assert!(!frames.poll(10.0));
    assert_eq!(frames.header().status, Status::Missing);
    assert!(take(&mut frames).is_none());
    let writer = Writer::create(&name, SLOT, true);
    writer.device("Kitchen iPhone", "iPhone14,8", "4711");
    assert!(!frames.poll(10.2), "tries again only every half second");
    assert!(frames.poll(10.6));
    let header = frames.header();
    assert_eq!((header.status, header.name.as_str(), header.pin.as_str()), (Status::Waiting, "Kitchen iPhone", "4711"));
}

#[test]
fn a_picture_is_handed_out_once() {
    let name = name("once");
    let mut writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    writer.state(RUNNING);
    writer.picture(100, 200, true, gray(7));
    assert!(frames.poll(1.0));
    assert_eq!(take(&mut frames), Some(((100, 200), [7, 7, 7, 0])));
    assert!(take(&mut frames).is_none());
    assert!(!frames.poll(1.1));
    frames.again();
    assert_eq!(take(&mut frames), Some(((100, 200), [7, 7, 7, 0])), "a new graphics device needs it again");
}

#[test]
fn pictures_without_a_difference_are_skipped() {
    for tells in [true, false] {
        let name = name(&format!("same-{tells}"));
        let mut writer = Writer::create(&name, SLOT, true);
        writer.tells_changes = tells;
        let mut frames = Frames::new(&name);
        writer.state(RUNNING);
        writer.picture(64, 64, true, gray(1));
        frames.poll(1.0);
        assert!(take(&mut frames).is_some());
        for _ in 0..5 {
            writer.picture(64, 64, false, gray(1));
            assert!(frames.poll(1.0));
            assert!(take(&mut frames).is_none(), "tells changes: {tells}");
        }
        writer.picture(64, 64, true, gray(2));
        frames.poll(1.0);
        assert_eq!(take(&mut frames), Some(((64, 64), [2, 2, 2, 0])));
        // Turned, with the same bytes: that is a new picture.
        writer.picture(32, 128, true, gray(2));
        frames.poll(1.0);
        assert_eq!(take(&mut frames), Some(((32, 128), [2, 2, 2, 0])));
    }
}

#[test]
fn a_picture_overwritten_while_copying_is_not_accepted() {
    for tells in [true, false] {
        let name = name(&format!("torn-{tells}"));
        let mut writer = Writer::create(&name, SLOT, true);
        writer.tells_changes = tells;
        let mut frames = Frames::new(&name);
        writer.state(RUNNING);
        writer.picture(64, 64, true, gray(1));
        frames.poll(1.0);
        // Three pictures later the slot belongs to another picture. The reader has the old header.
        (2..5).for_each(|i| writer.picture(64, 64, true, gray(i)));
        assert!(take(&mut frames).is_none());
        frames.poll(1.0);
        assert_eq!(take(&mut frames), Some(((64, 64), [4, 4, 4, 0])));
    }
}

#[test]
fn torn_in_the_middle_of_the_copy() {
    let name = name("middle");
    let mut writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    writer.state(RUNNING);
    writer.picture(64, 64, true, gray(1));
    frames.poll(1.0);
    let done = frames.picture(1.0, |p| {
        (0..3).for_each(|_| writer.picture(64, 64, true, gray(9)));
        Ok::<_, Infallible>((p.whole)())
    });
    assert_eq!(done, Ok(false));
}

#[test]
fn a_dead_writer_is_noticed_and_a_new_one_starts_from_one() {
    let name = name("dead");
    let mut writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    writer.state(RUNNING);
    (0..5).for_each(|i| writer.picture(64, 64, true, gray(i)));
    frames.poll(1.0);
    assert!(take(&mut frames).is_some());
    // Its last heartbeat was four seconds ago, and it died while it changed the header.
    writer.put(48, clock::nanos() - 4_000_000_000);
    writer.begin();
    assert!(frames.poll(1.5));
    assert_eq!(frames.header().status, Status::Missing);
    // The memory still exists as long as anybody holds it. That does not make the writer alive.
    assert!(!frames.poll(2.1));
    drop(writer);
    let mut writer = Writer::create(&name, SLOT, true);
    writer.state(RUNNING);
    writer.picture(64, 64, true, gray(77));
    assert!(frames.poll(2.7));
    assert_eq!(take(&mut frames), Some(((64, 64), [77, 77, 77, 0])));
}

#[test]
fn a_writer_that_restarts_in_the_same_memory() {
    let name = name("restart");
    let mut writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    writer.state(RUNNING);
    (0..5).for_each(|i| writer.picture(64, 64, true, gray(i)));
    frames.poll(1.0);
    assert!(take(&mut frames).is_some());
    let mut second = Writer::create(&name, SLOT, true);
    second.state(RUNNING);
    second.picture(64, 64, true, gray(50));
    second.state(RUNNING);
    second.state(RUNNING);
    second.state(RUNNING);
    frames.poll(1.1);
    assert_eq!(take(&mut frames), Some(((64, 64), [50, 50, 50, 0])));
}

#[test]
fn sleep_does_not_look_like_a_dead_writer() {
    let name = name("sleep");
    let writer = Writer::create(&name, SLOT, true);
    writer.state(WAITING);
    let mut frames = Frames::new(&name);
    frames.poll(1.0);
    writer.put(48, clock::nanos() - 60_000_000_000);
    assert!(!frames.poll(61.0), "the first look after the pause");
    assert_eq!(frames.header().status, Status::Waiting);
    assert!(!frames.poll(63.0));
    assert!(frames.poll(64.5), "and still no heartbeat three seconds later");
    assert_eq!(frames.header().status, Status::Missing);
}

#[test]
fn nonsense_in_the_memory_is_never_followed() {
    let name = name("nonsense");
    let mut writer = Writer::create(&name, SLOT, true);
    writer.state(RUNNING);
    writer.picture(64, 64, true, gray(1));
    let mut frames = Frames::new(&name);
    frames.poll(1.0);
    assert!(take(&mut frames).is_some());
    for (offset, value) in [(24, 3u32), (24, u32::MAX), (28, 0), (28, 9000), (32, u32::MAX), (36, 4), (36, u32::MAX)] {
        writer.picture(64, 64, true, gray(2));
        writer.begin();
        writer.put(offset, value);
        writer.put(60, 1000u32 + 2 * offset as u32 + value % 2 * 2);
        assert!(!frames.poll(1.0), "offset {offset} = {value}");
        writer.state(RUNNING);
    }
    // Text that is neither UTF-8 nor ended, and a PIN with letters.
    writer.bytes(64, &[0xFF; 64]);
    writer.bytes(160, b"12ab\x07678");
    writer.picture(64, 64, true, gray(3));
    writer.state(INTERRUPTED);
    assert!(frames.poll(1.0));
    assert_eq!(frames.header().status, Status::Interrupted);
    assert_eq!(frames.header().pin, "");
    assert_eq!(frames.header().name.chars().count(), 64);
    assert!(take(&mut frames).is_some());
}

#[test]
fn it_says_whether_an_iphone_wants_the_code() {
    let name = name("code");
    let writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    for (value, wanted) in [(0u32, Wanted::No), (1, Wanted::Soon), (2, Wanted::Now), (3, Wanted::No), (u32::MAX, Wanted::No)] {
        writer.put(172, value);
        writer.state(WAITING);
        frames.poll(1.0);
        assert_eq!(frames.header().wants_pin, wanted, "{value}");
    }
}

#[test]
fn an_iphone_that_connects_and_a_state_from_the_future() {
    let name = name("states");
    let writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    for (state, status) in
        [(CONNECTING, Status::Connecting), (WAITING, Status::Waiting), (ASLEEP, Status::Asleep), (9, Status::Waiting), (RUNNING, Status::Connecting)]
    {
        writer.state(state);
        frames.poll(clock::now());
        assert_eq!(frames.header().status, status, "state {state} without a picture");
    }
}

/// On a screen without movement the iPhone sends nothing for minutes. That is no reason to take it away from people.
#[test]
fn a_picture_that_stands_still_stays_live() {
    let name = name("still");
    let mut writer = Writer::create(&name, SLOT, true);
    writer.picture(16, 16, true, gray(1));
    writer.put(40, clock::nanos() - 300_000_000_000);
    writer.state(RUNNING);
    let mut frames = Frames::new(&name);
    frames.poll(clock::now());
    assert_eq!(frames.header().status, Status::Running);
    assert!(take(&mut frames).is_some());
}

#[test]
fn a_locked_iphone_leaves_its_last_picture() {
    let name = name("asleep");
    let mut writer = Writer::create(&name, SLOT, true);
    writer.picture(16, 16, true, gray(1));
    writer.state(ASLEEP);
    let mut frames = Frames::new(&name);
    frames.poll(clock::now());
    assert_eq!(frames.header().status, Status::Asleep);
    writer.picture(16, 16, true, gray(2));
    frames.poll(clock::now());
    assert_eq!(frames.header().status, Status::Running);
}

#[test]
fn foreign_or_short_memory_is_left_alone() {
    let name = name("foreign");
    let writer = Writer::create(&name, SLOT, true);
    writer.bytes(0, b"SOMETHIN");
    assert!(!Frames::new(&name).poll(1.0));
    writer.bytes(0, b"MHFRAME1");
    writer.put(8, u32::MAX);
    assert!(!Frames::new(&name).poll(1.0), "slots larger than the memory");
    writer.put(8, 0u32);
    assert!(!Frames::new(&name).poll(1.0));
}

#[test]
fn the_bell_rings_for_every_change() {
    let name = name("bell");
    let mut writer = Writer::create(&name, SLOT, true);
    let mut frames = Frames::new(&name);
    frames.poll(1.0);
    let rings = |frames: &Frames| unsafe { WaitForSingleObject(frames.wait(1.0).0.unwrap(), 0) == WAIT_OBJECT_0 };
    for i in 0..9 {
        assert!(!rings(&frames), "nothing happened yet, round {i}");
        if i % 2 == 0 {
            writer.state(WAITING)
        } else {
            writer.picture(16, 16, true, gray(i))
        }
        assert!(rings(&frames));
        frames.poll(1.0);
    }
    frames.false_alarm(5.0);
    assert!(frames.wait(5.0).0.is_none(), "a bell that rings without news is ignored for a moment");
    assert!(frames.wait(5.1).0.is_some());
}

#[test]
fn a_writer_without_bells_is_asked_regularly() {
    let name = name("no-bell");
    let mut writer = Writer::create(&name, SLOT, false);
    let mut frames = Frames::new(&name);
    frames.poll(100.0);
    writer.picture(16, 16, true, gray(1));
    frames.poll(100.0);
    frames.picture(100.0, |p| Ok::<_, Infallible>((p.whole)())).unwrap();
    let (bell, seconds) = frames.wait(100.0);
    assert!(bell.is_none() && seconds < 0.005);
    assert!(frames.wait(102.0).1 > 0.01, "less often when the picture stands still");
}
