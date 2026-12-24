// SPDX-License-Identifier: FSL-1.1-MIT
//! Hand movements against an imagined glass that complains about everything a real finger cannot do.

use mirrorhand::anim::Time;
use mirrorhand::control::Phase;
use mirrorhand::touch::{Hand, Spot, spot};

#[derive(Default)]
struct Glass {
    now: Time,
    hand: Hand,
    /// Where each finger lies, since when, and when it was last heard of.
    lies: [Option<(Spot, Time, Time)>; 2],
    lifted: [Option<Time>; 2],
    /// Time, finger, phase, place: everything that arrived.
    log: Vec<(Time, u8, Phase, Spot)>,
    /// How long each touch lasted.
    lasted: Vec<f64>,
    /// The shortest time between two reports of a lying finger.
    closest: f64,
}

impl Glass {
    fn new() -> Glass {
        let mut glass = Glass { now: 100.0, closest: 1.0, ..Default::default() };
        glass.hand.shape(2.16);
        glass
    }

    /// Lets time pass in the steps in which a window would call `tick`: when something is due, or at every refresh.
    fn wait(&mut self, seconds: f64) {
        let end = self.now + seconds;
        loop {
            self.tick();
            let due = self.hand.next(self.now).unwrap_or(f64::MAX).max(self.now + 0.001);
            if due > end {
                break;
            }
            self.now = due;
        }
        self.now = end;
        self.tick();
    }

    fn tick(&mut self) {
        for (id, phase, at) in self.hand.tick(self.now) {
            let i = id as usize - 1;
            assert!((0.0..=1.0).contains(&at.x) && (0.0..=1.0).contains(&at.y), "off the glass: {at:?}");
            match phase {
                Phase::Down => {
                    assert!(self.lies[i].is_none(), "down twice");
                    assert!(self.lifted[i].is_none_or(|t| self.now - t >= 0.0249), "too soon after lifting");
                    self.lies[i] = Some((at, self.now, self.now));
                }
                Phase::Move => {
                    let finger = self.lies[i].as_mut().expect("moves without lying there");
                    self.closest = self.closest.min(self.now - finger.2);
                    (finger.0, finger.2) = (at, self.now);
                }
                Phase::Up => {
                    let (_, since, _) = self.lies[i].take().expect("lifted without lying there");
                    self.lasted.push(self.now - since);
                    self.lifted[i] = Some(self.now);
                }
            }
            self.log.push((self.now, id, phase, at));
        }
        for finger in self.lies.iter().flatten() {
            assert!(self.now - finger.2 < 0.5, "silent for too long, the other side would lift it");
        }
    }

    fn fingers(&self) -> usize {
        self.lies.iter().flatten().count()
    }

    /// How far all fingers together have moved, the way the page follows them.
    fn travelled(&self) -> Spot {
        let mut last: [Option<Spot>; 2] = [None; 2];
        let mut sum = Spot::default();
        for (_, id, phase, at) in &self.log {
            let last = &mut last[*id as usize - 1];
            if let (Phase::Move, Some(from)) = (phase, *last) {
                sum = spot(sum.x + at.x - from.x, sum.y + at.y - from.y);
            }
            *last = (*phase != Phase::Up).then_some(*at);
        }
        sum
    }

    fn phases(&self) -> Vec<Phase> {
        self.log.iter().map(|l| l.2).collect()
    }
}

const MIDDLE: Spot = spot(0.5, 0.5);

#[test]
fn a_click_is_a_tap_that_is_long_enough() {
    let mut glass = Glass::new();
    glass.hand.press(spot(0.25, 0.75), false, glass.now);
    glass.wait(0.004);
    assert_eq!(glass.fingers(), 1, "the finger goes down at once, not after the button is released");
    glass.hand.release(glass.now);
    glass.wait(0.05);
    assert_eq!(glass.fingers(), 1);
    glass.wait(0.05);
    assert_eq!(glass.phases(), [Phase::Down, Phase::Up]);
    assert!(glass.log.iter().all(|l| l.3 == spot(0.25, 0.75)));
    assert!((0.0699..0.08).contains(&glass.lasted[0]), "{:?}", glass.lasted);
    assert_eq!(glass.hand.next(glass.now), None, "nothing to do afterwards");
}

#[test]
fn a_fast_double_click_stays_two_taps() {
    let mut glass = Glass::new();
    for _ in 0..2 {
        glass.hand.press(MIDDLE, false, glass.now);
        glass.wait(0.01);
        glass.hand.release(glass.now);
        glass.wait(0.03);
    }
    glass.wait(0.5);
    assert_eq!(glass.phases(), [Phase::Down, Phase::Up, Phase::Down, Phase::Up]);
    assert!(glass.lasted.iter().all(|l| *l >= 0.0699), "{:?}", glass.lasted);
}

#[test]
fn holding_and_moving_drags_and_the_edge_holds_the_finger() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, false, glass.now);
    for i in 0..40 {
        glass.hand.drag(spot(0.5 + 0.03 * i as f32, 0.5 - 0.05 * i as f32), glass.now);
        glass.wait(0.008);
    }
    glass.hand.release(glass.now);
    glass.wait(0.01);
    assert_eq!(glass.log.last().unwrap().2, Phase::Up, "a swipe ends at once, so that the page slides on");
    assert_eq!(glass.log.last().unwrap().3, spot(1.0, 0.0));
}

#[test]
fn a_fast_mouse_is_thinned_out_and_the_newest_place_counts() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, false, glass.now);
    glass.wait(0.02);
    for i in 1..=300 {
        glass.hand.drag(spot(0.5 + 0.001 * i as f32, 0.5), glass.now);
        glass.wait(0.001);
        let shown = glass.lies[0].unwrap().0.x;
        assert!((0.5 + 0.001 * i as f32) - shown < 0.0135, "more than one step behind: {shown} after {i} ms");
    }
    assert!(glass.closest > 0.0119, "{}", glass.closest);
    glass.hand.release(glass.now);
    glass.tick();
    assert!((glass.log.last().unwrap().3.x - 0.8).abs() < 1e-6, "lifting does not wait and is exact");
}

#[test]
fn a_finger_that_rests_is_still_reported() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, false, glass.now);
    glass.wait(5.0); // `tick` checks that it is never silent for long
    assert_eq!(glass.fingers(), 1);
    let still = glass.log.iter().filter(|l| l.2 == Phase::Move).count();
    assert!((15..25).contains(&still), "but not more often than needed: {still}");
    glass.hand.release(glass.now);
    glass.wait(0.01);
    assert_eq!(glass.fingers(), 0);
}

#[test]
fn the_right_button_is_a_long_press() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, true, glass.now);
    glass.wait(0.05);
    glass.hand.drag(spot(0.52, 0.51), glass.now);
    glass.hand.release(glass.now);
    glass.wait(1.0);
    assert!(glass.lasted[0] >= 0.5999, "{:?}", glass.lasted);
    assert_eq!(glass.travelled(), Spot::default(), "a hand that trembles must not turn it into a swipe");
    // Held longer, it can drag an icon away.
    glass.hand.press(MIDDLE, true, glass.now);
    glass.wait(0.7);
    glass.hand.drag(spot(0.8, 0.2), glass.now);
    glass.wait(0.1);
    glass.hand.release(glass.now);
    glass.wait(0.1);
    assert_eq!(glass.log.last().unwrap().3, spot(0.8, 0.2));
}

#[test]
fn a_right_drag_that_begins_early_catches_up() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, true, glass.now);
    glass.wait(0.1);
    glass.hand.drag(spot(0.7, 0.7), glass.now);
    glass.wait(0.3);
    assert_eq!(glass.lies[0].unwrap().0, MIDDLE);
    glass.wait(0.3);
    assert!((glass.lies[0].unwrap().0.x - 0.7).abs() < 0.001, "after the long press it goes where the pointer is");
}

#[test]
fn one_notch_scrolls_a_tenth_of_the_page_and_does_not_throw_it() {
    for (notches, down) in [(-1.0, false), (1.0, true)] {
        let mut glass = Glass::new();
        glass.hand.wheel(MIDDLE, notches, false, false, glass.now);
        glass.wait(1.0);
        assert_eq!(glass.fingers(), 0);
        let way = glass.travelled();
        assert!((way.y.abs() - 0.112).abs() < 0.002 && way.x == 0.0, "{way:?}");
        assert_eq!(way.y > 0.0, down, "content follows the finger");
        let last_real = glass.log.iter().rfind(|l| l.2 == Phase::Move).unwrap().3.y;
        let moving = glass.log.iter().filter(|l| (l.3.y - last_real).abs() > 0.002).map(|l| l.0).reduce(f64::max).unwrap();
        assert!(glass.log.last().unwrap().0 - moving > 0.12, "the finger rests before it leaves");
        assert!(glass.now - glass.log.last().unwrap().0 > 0.2, "and all is over soon");
    }
}

#[test]
fn the_page_answers_at_once_when_the_wheel_begins_to_turn() {
    for (notches, sideways, fine) in [(-1.0, false, false), (1.0, false, false), (1.0, true, false), (-0.3, false, true)] {
        let mut glass = Glass::new();
        glass.hand.wheel(MIDDLE, notches, sideways, fine, glass.now);
        glass.wait(0.013);
        assert_eq!(glass.phases(), [Phase::Down, Phase::Move], "as soon as Bluetooth takes the next one");
        let way = glass.travelled();
        let (way, wide) = if sideways { (way.x.abs(), 2.16) } else { (way.y.abs(), 1.0) };
        // iOS does not count the first 10 points, so this has to be clearly more.
        assert!(way > 2.0 * 0.012 * wide, "{way} at once for {notches}");
        glass.wait(0.09);
        let soon = glass.travelled();
        let all = (0.012 + 0.1 * notches.abs()) * wide;
        assert!(soon.x.abs().max(soon.y.abs()) > 0.8 * all, "and most of the way within 100 ms: {soon:?} of {all}");
    }
}

#[test]
fn a_long_way_is_walked_with_two_hands() {
    let mut glass = Glass::new();
    for _ in 0..30 {
        glass.hand.wheel(MIDDLE, -1.0, false, false, glass.now);
        glass.wait(0.03);
    }
    glass.wait(3.0);
    assert_eq!(glass.fingers(), 0);
    let way = glass.travelled().y;
    assert!((way + 3.012).abs() < 0.01, "nothing is lost at the edges: {way}");
    // At every moment between the first touch and the last lift a finger holds the page.
    let mut lying: i32 = 0;
    for (i, (_, _, phase, at)) in glass.log.iter().enumerate() {
        lying += match phase {
            Phase::Down => 1,
            Phase::Up => -1,
            Phase::Move => 0,
        };
        assert!(lying > 0 || i == glass.log.len() - 1, "let go in the middle");
        assert!((0.07..=0.93).contains(&at.y), "too close to the edge: {at:?}");
    }
}

#[test]
fn turning_the_wheel_back_takes_effect_at_once() {
    let mut glass = Glass::new();
    (0..5).for_each(|_| glass.hand.wheel(MIDDLE, -1.0, false, false, glass.now));
    glass.wait(0.03);
    let low = glass.lies[0].unwrap().0.y;
    glass.hand.wheel(MIDDLE, 1.0, false, false, glass.now);
    glass.wait(0.06);
    assert!(glass.lies[0].unwrap().0.y > low);
}

/// Wheels with a high resolution report parts of a step, some of them 120. However slowly somebody turns, the parts are
/// as much as the whole.
#[test]
fn a_wheel_that_reports_parts_of_a_step_loses_none() {
    for parts in [4, 8, 120] {
        for pause in [0.001, 0.015, 0.06, 0.4] {
            for sign in [-1.0, 1.0] {
                let mut glass = Glass::new();
                for _ in 0..2 * parts {
                    glass.hand.wheel(MIDDLE, sign / parts as f32, false, false, glass.now);
                    glass.wait(pause);
                }
                glass.wait(1.0);
                // Every time the finger comes down, the first 10 points do not count for iOS.
                let begun = glass.log.iter().filter(|l| l.2 == Phase::Down).count() as f32;
                let page = glass.travelled().y * sign - 0.012 * begun;
                assert!((page - 0.2).abs() < 0.0005, "{page} for 2 steps in {parts} parts every {pause} s");
            }
        }
    }
}

/// The wheel springs back a little when it falls into its step. That may not cancel what was on its way.
#[test]
fn a_part_backwards_takes_only_itself_away() {
    let mut glass = Glass::new();
    for notches in [-0.125; 8].into_iter().chain([0.125]) {
        glass.hand.wheel(MIDDLE, notches, false, false, glass.now);
        glass.wait(0.003);
    }
    glass.wait(1.0);
    let way = glass.travelled().y;
    assert!((way + 0.012 + 0.0875).abs() < 0.0005, "{way}");
}

/// Fingers on a touchpad never move quite straight, a wheel does. Whoever presses Shift while it turns means it.
#[test]
fn parts_to_the_side_count_at_once_after_parts_upright() {
    let way = |before: usize| {
        let mut glass = Glass::new();
        for sideways in [false].repeat(before).into_iter().chain([true; 8]) {
            glass.hand.wheel(MIDDLE, 0.125, sideways, false, glass.now);
            glass.wait(0.03);
        }
        glass.wait(1.0);
        glass.travelled().x
    };
    assert!(way(0) < -0.03 && (way(8) - way(0)).abs() < 0.0005, "{} {}", way(8), way(0));
}

#[test]
fn a_planned_swipe_goes_its_way_and_stops_before_it_leaves() {
    let mut glass = Glass::new();
    let (from, to) = (spot(0.9, 0.0), spot(0.9, 0.4));
    glass.hand.swipe(from, to, glass.now);
    glass.hand.wheel(MIDDLE, 1.0, false, false, glass.now); // does not disturb it
    glass.hand.pinch(MIDDLE, 1.0, glass.now);
    glass.wait(0.1);
    assert_eq!((glass.fingers(), glass.hand.shown()), (1, [None; 2]), "nobody steers this finger");
    glass.wait(1.0);
    let (first, last) = (glass.log[0], *glass.log.last().unwrap());
    assert_eq!((first.2, first.3, last.2, last.3), (Phase::Down, from, Phase::Up, to));
    assert!(glass.log.iter().all(|l| l.1 == 1 && l.3.x == 0.9));
    assert!((0.4..0.6).contains(&glass.lasted[0]), "{:?}", glass.lasted);
    let there = glass.log.iter().find(|l| l.3.y >= 0.399).unwrap().0;
    assert!(last.0 - there >= 0.15, "without momentum");
    assert_eq!(glass.hand.next(glass.now), None);
    // A finger of the person goes on, and one that comes later takes over.
    glass.hand.press(MIDDLE, false, glass.now);
    glass.hand.swipe(from, to, glass.now);
    glass.wait(0.1);
    assert_eq!(glass.lies[0].unwrap().0, MIDDLE);
    glass.hand.release(glass.now);
    glass.wait(0.1);
    glass.hand.swipe(from, to, glass.now);
    glass.wait(0.1);
    glass.hand.press(MIDDLE, false, glass.now);
    glass.wait(0.05);
    assert_eq!(glass.lies[0].unwrap().0, MIDDLE);
}

#[test]
fn a_touchpad_is_followed_closely() {
    let mut glass = Glass::new();
    let mut wanted = 0.0;
    for i in 0..60 {
        let notches = -0.2 * (1.0 - i as f32 / 60.0);
        wanted += notches * 0.1;
        glass.hand.wheel(MIDDLE, notches, false, true, glass.now);
        // Hands never move quite straight; the page must not wobble sideways.
        glass.hand.wheel(MIDDLE, 0.02, true, true, glass.now);
        glass.wait(0.008);
        if i > 10 {
            let behind = (glass.travelled().y - wanted + 0.012).abs();
            assert!(behind < 0.08, "{behind} behind after {i} steps"); // most while one hand takes over from the other
        }
    }
    glass.wait(1.0);
    assert!((glass.travelled().y - (wanted - 0.012)).abs() < 0.002);
    assert_eq!(glass.travelled().x, 0.0);
}

#[test]
fn sideways_the_page_follows_too() {
    let mut glass = Glass::new();
    glass.hand.wheel(MIDDLE, 1.0, true, false, glass.now);
    glass.wait(1.0);
    let way = glass.travelled();
    assert!(way.x < -0.2 && way.y.abs() < 0.001, "tilting right shows what lies on the right: {way:?}");
}

#[test]
fn pinching_moves_two_fingers_apart_and_together() {
    for notches in [0.2, -0.2] {
        let mut glass = Glass::new();
        for _ in 0..6 {
            glass.hand.pinch(spot(0.95, 0.02), notches, glass.now);
            glass.wait(0.016);
        }
        glass.wait(1.0);
        assert_eq!(glass.fingers(), 0);
        let apart = |i: usize, j: usize| (glass.log[i].3.y - glass.log[j].3.y).abs();
        let begin = apart(0, 1);
        let end = apart(glass.log.len() - 2, glass.log.len() - 1);
        assert_eq!((glass.log[0].1, glass.log[1].1), (1, 2));
        assert_eq!(end > begin, notches > 0.0, "{begin} {end}");
    }
}

#[test]
fn fingers_on_a_touch_screen_pass_through() {
    let mut glass = Glass::new();
    glass.hand.touch(70, Phase::Down, spot(0.2, 0.2), glass.now);
    glass.hand.touch(71, Phase::Down, spot(0.8, 0.8), glass.now);
    glass.hand.touch(72, Phase::Down, spot(0.5, 0.5), glass.now); // a third one has no place
    glass.wait(0.1);
    assert_eq!(glass.fingers(), 2);
    glass.hand.touch(72, Phase::Move, spot(0.1, 0.1), glass.now);
    glass.hand.touch(71, Phase::Move, spot(0.6, 1.4), glass.now);
    glass.wait(0.01);
    assert_eq!(glass.lies[1].unwrap().0, spot(0.6, 1.0));
    glass.hand.touch(70, Phase::Up, spot(0.2, 0.2), glass.now);
    glass.hand.touch(73, Phase::Down, spot(0.3, 0.3), glass.now);
    glass.wait(0.05);
    assert_eq!(glass.fingers(), 2, "the free finger takes the next touch");
    glass.hand.wheel(MIDDLE, 1.0, false, false, glass.now); // ignored while fingers are down
    for pointer in [71, 72, 73] {
        glass.hand.touch(pointer, Phase::Up, spot(0.2, 0.2), glass.now);
    }
    glass.wait(0.2);
    assert_eq!(glass.fingers(), 0);
    assert_eq!(glass.hand.next(glass.now), None);
}

#[test]
fn one_thing_at_a_time() {
    // Whatever is going on, a new press ends it first, and no finger is left over.
    type Start = fn(&mut Hand, Time);
    let starts: [Start; 5] = [
        |h, t| h.press(MIDDLE, false, t),
        |h, t| h.press(MIDDLE, true, t),
        |h, t| h.wheel(MIDDLE, -5.0, false, false, t),
        |h, t| h.pinch(MIDDLE, 0.3, t),
        |h, t| h.touch(9, Phase::Down, MIDDLE, t),
    ];
    for start in starts {
        for wait in [0.0, 0.01, 0.3] {
            let mut glass = Glass::new();
            start(&mut glass.hand, glass.now);
            glass.wait(wait);
            glass.hand.press(spot(0.1, 0.9), false, glass.now);
            glass.wait(0.2);
            assert_eq!(glass.fingers(), 1);
            glass.hand.release(glass.now);
            glass.wait(0.2);
            assert_eq!(glass.fingers(), 0);
            assert_eq!(glass.log.last().unwrap().3, spot(0.1, 0.9));
        }
    }
}

#[test]
fn lift_ends_everything_and_forget_says_nothing() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, false, glass.now);
    glass.wait(0.01);
    glass.hand.lift(glass.now);
    glass.wait(0.001);
    assert_eq!(glass.fingers(), 0, "at once, also when the tap was short");
    glass.hand.drag(spot(0.6, 0.6), glass.now);
    glass.hand.release(glass.now);
    glass.wait(0.5);
    assert_eq!(glass.fingers(), 0, "the rest of the drag is ignored");
    glass.hand.pinch(MIDDLE, 0.3, glass.now);
    glass.wait(0.1);
    glass.hand.forget();
    assert_eq!(glass.hand.next(glass.now), None);
    assert!(glass.hand.tick(glass.now + 1.0).is_empty());
}

#[test]
fn only_fingers_that_a_person_steers_are_shown() {
    let mut glass = Glass::new();
    glass.hand.press(MIDDLE, false, glass.now);
    glass.wait(0.01);
    assert_eq!(glass.hand.shown().iter().flatten().count(), 1);
    glass.hand.wheel(MIDDLE, 1.0, false, false, glass.now); // turning the wheel while dragging changes nothing
    glass.hand.release(glass.now);
    glass.wait(0.2);
    glass.hand.wheel(MIDDLE, 1.0, false, false, glass.now);
    glass.wait(0.05);
    assert_eq!((glass.fingers(), glass.hand.shown()), (1, [None; 2]));
}
