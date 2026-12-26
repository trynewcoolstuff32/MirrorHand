// SPDX-License-Identifier: FSL-1.1-MIT
//! Everything that decides how MirrorHand looks, in one place: colours, sizes, corners, letters, and how long movements
//! take. Whoever changes the design changes this file. What is drawn with these numbers stands in the file with the name
//! of the section, the shapes of the symbols in `icons.rs`, and all texts in `words.rs`.
//!
//! Sizes are pixels at a scaling of 100 %, where nothing else is said. Letters are a size and a weight.

use crate::canvas::{Color, rgb};
use crate::geometry::{Point, Rect, point, rect};
use crate::text::{Font, Weight};

pub const BLACK: Color = rgb(0x000000);
pub const WHITE: Color = rgb(0xFFFFFF);

/// What the drawer and the card above the clock say with colour.
pub const READY: Color = rgb(0x32D74B);
pub const WORKING: Color = rgb(0x0A84FF);
pub const ASKING: Color = rgb(0xFF9F0A);
/// The warm orange with which Claude marks a screen that it is working on.
pub const AI_AT_WORK: Color = rgb(0xD97757);
pub const HUMAN: Color = rgb(0xBF5AF2);
pub const LOST: Color = rgb(0xFF453A);

/// The colours of light, dark, or a theme with high contrast. What lets something shine through is made for both, the
/// glass and the page.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Surface {
    /// The ground of a window, at the top and at the bottom. Never transparent.
    pub page: [Color; 2],
    /// Over the blurred desktop, beside the page of the main window.
    pub side: Color,
    /// The one main thing of a page, and what is selected. Then what stands on it.
    pub blue: Color,
    pub on_blue: Color,
    /// A button that matters less, and the line around it.
    pub grey: Color,
    pub grey_line: Color,
    /// Text that explains, and symbols that wait.
    pub faint: Color,
    /// Between two rows.
    pub line: Color,
    /// Something is connected.
    pub good: Color,
    /// Over the blurred desktop, at the top and at the bottom.
    pub glass: [Color; 2],
    /// The same for a menu, whose text has to be readable over anything.
    pub sheet: Color,
    /// Instead of both where Windows shows no transparency.
    pub solid: Color,
    /// Where people write. Never transparent, because Windows draws the text on it.
    pub field: Color,
    /// The bright line where light catches the edge, at the top and at the bottom.
    pub rim: [Color; 2],
    pub ink: Color,
    /// The logo: line of its front square, line of the one behind, and the panes.
    pub mark: [Color; 3],
    pub hover: Color,
    pub pressed: Color,
    /// The button that closes, under the mouse and pressed, and its cross then. Red, as in every window.
    pub close: [Color; 2],
    pub on_close: Color,
    pub shadow: Color,
}

const CLOSE: [Color; 2] = [rgb(0xC42B1C), rgb(0xA8261A)];

pub const LIGHT: Surface = Surface {
    page: [rgb(0xF9F8F9), rgb(0xF5F4F7)],
    side: Color { r: 0.92, g: 0.90, b: 0.89, a: 0.50 },
    blue: rgb(0x007AFF),
    on_blue: WHITE,
    grey: Color { r: 0.09, g: 0.07, b: 0.13, a: 0.085 },
    grey_line: Color { r: 0.09, g: 0.07, b: 0.13, a: 0.05 },
    faint: Color { r: 0.07, g: 0.05, b: 0.09, a: 0.62 },
    line: Color { r: 0.12, g: 0.07, b: 0.13, a: 0.11 },
    good: rgb(0x35CD10),
    glass: [Color { r: 0.925, g: 0.91, b: 0.91, a: 0.82 }, Color { r: 0.855, g: 0.85, b: 0.865, a: 0.84 }],
    sheet: Color { r: 0.93, g: 0.92, b: 0.925, a: 0.86 },
    solid: rgb(0xE2DFE1),
    field: rgb(0xFBFAFB),
    rim: [Color { r: 1.0, g: 1.0, b: 1.0, a: 0.78 }, Color { r: 1.0, g: 1.0, b: 1.0, a: 0.62 }],
    ink: rgb(0x0B0A0C),
    mark: [rgb(0x007AFF), rgb(0x4DA3FF), rgb(0xDDEBFD)],
    hover: Color { r: 0.09, g: 0.07, b: 0.13, a: 0.07 },
    pressed: Color { r: 0.09, g: 0.07, b: 0.13, a: 0.14 },
    close: CLOSE,
    on_close: WHITE,
    shadow: Color { r: 0.03, g: 0.02, b: 0.04, a: 0.50 },
};

pub const DARK: Surface = Surface {
    page: [rgb(0x232225), rgb(0x1E1D20)],
    side: Color { r: 0.14, g: 0.135, b: 0.15, a: 0.55 },
    blue: rgb(0x0A84FF),
    on_blue: WHITE,
    grey: Color { r: 1.0, g: 1.0, b: 1.0, a: 0.13 },
    grey_line: Color { r: 1.0, g: 1.0, b: 1.0, a: 0.05 },
    faint: Color { r: 0.93, g: 0.92, b: 0.96, a: 0.62 },
    line: Color { r: 1.0, g: 1.0, b: 1.0, a: 0.12 },
    good: rgb(0x32D74B),
    glass: [Color { r: 0.20, g: 0.195, b: 0.21, a: 0.86 }, Color { r: 0.145, g: 0.14, b: 0.155, a: 0.87 }],
    sheet: Color { r: 0.155, g: 0.15, b: 0.165, a: 0.88 },
    solid: rgb(0x2B2A2D),
    field: rgb(0x19181B),
    rim: [Color { r: 1.0, g: 1.0, b: 1.0, a: 0.24 }, Color { r: 1.0, g: 1.0, b: 1.0, a: 0.12 }],
    ink: rgb(0xF5F4F7),
    mark: [rgb(0x64B1FF), rgb(0x0A84FF), rgb(0x1F3A5C)],
    hover: Color { r: 1.0, g: 1.0, b: 1.0, a: 0.09 },
    pressed: Color { r: 1.0, g: 1.0, b: 1.0, a: 0.17 },
    close: CLOSE,
    on_close: WHITE,
    shadow: Color { r: 0.0, g: 0.0, b: 0.0, a: 0.60 },
};

/// The colours of a high contrast theme: ground, text, what is chosen, and the text on that. Nothing is only a shade of
/// something else there: what has a ground of its own in the other two has a line around it.
pub const fn contrast(ground: Color, ink: Color, chosen: Color, on_chosen: Color) -> Surface {
    let clear = Color { a: 0.0, ..BLACK };
    Surface {
        page: [ground; 2],
        side: ground,
        blue: chosen,
        on_blue: on_chosen,
        grey: ground,
        grey_line: ink,
        faint: ink,
        line: ink,
        good: chosen,
        glass: [ground; 2],
        sheet: ground,
        solid: ground,
        field: ground,
        rim: [ink; 2],
        ink,
        mark: [ink, ink, clear],
        hover: chosen.alpha(0.45),
        pressed: chosen,
        close: [chosen.alpha(0.45), chosen],
        on_close: ink,
        shadow: clear,
    }
}

/// A shadow below a thing: how soft its edge is, how far down it lies, and how dark it is.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Shadow {
    pub blur: f32,
    pub down: f32,
    pub dark: f32,
}

/// The typeface. Its weights are a little heavier than their names say: Segoe looks thin next to Apple's typeface.
pub mod font {
    pub const FAMILY: &str = "Segoe UI Variable";
    /// Windows 10 has only its predecessor with fixed weights.
    pub const FAMILY_BEFORE: &str = "Segoe UI";
    /// The text field belongs to Windows, which wants the cut for this size by its name.
    pub const FAMILY_FIELD: &str = "Segoe UI Variable Text";

    pub const REGULAR: isize = 420;
    pub const MEDIUM: isize = 530;
    pub const SEMIBOLD: isize = 640;
    pub const BOLD: isize = 720;

    /// Height of a capital letter in parts of the size. Text is centred by its capitals.
    pub const CAPITAL: f32 = 0.7;
    /// Large letters are drawn finer: the optical size for each unit of size, and at most.
    pub const OPTICAL: f32 = 1.9;
    pub const OPTICAL_MOST: f32 = 36.0;
    /// And they are set tighter: from this size on, over so many sizes, and by how much for each of them.
    pub const TIGHT_FROM: f32 = 11.0;
    pub const TIGHT_OVER: f32 = 8.0;
    pub const TIGHT: f32 = -0.0027;
}

/// How things move. Fades are in seconds. A spring has roughly a duration in seconds, and a damping: 1 does not swing.
pub mod motion {
    use crate::anim::{Feel, Time};

    /// The phone gets another size or shape.
    pub const RESIZE: Feel = Feel { response: 0.38, damping: 0.86 };
    /// It comes and goes, from this part of its size.
    pub const APPEAR: Feel = Feel { response: 0.34, damping: 0.82 };
    pub const APPEARS_FROM: f32 = 0.94;
    pub const PHONE_IN: f32 = 0.22;
    pub const PHONE_OUT: f32 = 0.16;
    /// The mini window is let go, and an edge of the monitor pulls the phone.
    pub const THROW: Feel = Feel { response: 0.46, damping: 0.80 };
    pub const PULL: Feel = Feel { response: 0.20, damping: 0.88 };

    pub const BAR_IN: f32 = 0.18;
    pub const BAR_OUT: f32 = 0.14;
    /// A button lights up under the mouse.
    pub const LIGHT_IN: f32 = 0.10;
    pub const LIGHT_OUT: f32 = 0.18;
    pub const MENU: f32 = 0.12;

    /// The live picture takes over from the waiting screen.
    pub const TAKE_OVER: f32 = 0.45;
    /// The connection has stopped, or the iPhone is locked.
    pub const DIM: f32 = 0.4;
    pub const FLASH: f32 = 0.38;
    /// The frame around what an AI wants to press. It comes from so far outside, in units of the phone.
    pub const FRAME: f32 = 0.28;
    /// The orange frame comes and goes this softly.
    pub const AI_FRAME: f32 = 0.45;
    pub const FRAME_FROM: f32 = 14.0;

    /// The dot under a finger: it grows from this part of its size, and spreads by so much when it goes.
    pub const DOT_IN: f32 = 0.08;
    pub const DOT_OUT: f32 = 0.24;
    pub const DOT_FROM: f32 = 0.6;
    pub const DOT_SPREADS: f32 = 0.45;

    /// Files are held over the phone, and fly into the drawer. On the way they lose so much of their size, and at this
    /// part of the way they begin to vanish.
    pub const HELD_IN: f32 = 0.12;
    pub const HELD_OUT: f32 = 0.2;
    pub const FLIES: Time = 0.46;
    pub const FLIES_SMALLER: f32 = 0.78;
    pub const FLIES_VANISHES: f32 = 0.8;
    /// How much has arrived moves on.
    pub const PART: f32 = 0.15;

    /// The drawer gets another size. It has no end that swings.
    pub const DRAWER: Feel = Feel { response: 0.36, damping: 0.90 };
    /// Its new text replaces the old one: the old one is gone at 1 / LEAVES of the time, the new one begins at ARRIVES.
    pub const DRAWER_TEXT: f32 = 0.30;
    pub const DRAWER_LEAVES: f32 = 2.4;
    pub const DRAWER_ARRIVES: f32 = 0.25;
    /// Speed of its marks: the wave while an AI works, the ring while the connection is looked for or something is sent.
    pub const WAVE: f32 = 1.15;
    pub const SEARCH: f32 = 0.55;
    pub const SENDS: f32 = 0.9;

    /// The card above the clock, and how far it rises while it appears.
    pub const CARD_IN: f32 = 0.18;
    pub const CARD_OUT: f32 = 0.14;
    pub const CARD_RISES: f32 = 14.0;
    pub const CARD_GROWS: Feel = Feel { response: 0.32, damping: 0.90 };
    pub const CARD_TEXT: f32 = 0.22;

    pub const ARRIVAL_IN: f32 = 0.26;
    pub const ARRIVAL_OUT: f32 = 0.18;

    /// A page of the waiting screen takes the place of another one, and what else to look at appears there.
    pub const PAGE: f32 = 0.28;
    pub const HINT: f32 = 0.6;
    /// Marks that move all the time are drawn so often per second. That is enough for their size, and costs little.
    pub const MARKS_PER_SECOND: f64 = 30.0;
}

/// The blocks that the drawer, the windows and their pages are made of. Sizes are those of a window. In the drawer
/// everything is larger by the same factor.
pub mod ui {
    use super::{Font, Weight};

    pub const TEXT: Font = Font(15.4, Weight::Regular);
    pub const HEAD: Font = Font(16.6, Weight::Semibold);

    /// A button: its height and corners, the room beside its text, and its symbol with the room after it.
    pub const BUTTON: f32 = 35.0;
    pub const BUTTON_CORNER: f32 = 9.0;
    pub const BUTTON_AROUND: f32 = 19.0;
    pub const BUTTON_TEXT: Font = Font(15.4, Weight::Regular);
    pub const BUTTON_ICON: f32 = 16.0;
    pub const BUTTON_ICON_AFTER: f32 = 9.0;
    /// How much a blue button changes under the mouse, and how much darker it gets while it is pressed.
    pub const LIT_HOVER: f32 = 0.10;
    pub const LIT_PRESSED: f32 = 0.16;
    /// What cannot be used now.
    pub const OFF: f32 = 0.38;

    /// A row: where the middle of its symbol is, where its text begins, and how far before its end that stops.
    pub const ICON: f32 = 22.0;
    pub const ICON_AT: f32 = 24.0;
    pub const TEXT_AT: f32 = 50.0;
    pub const TEXT_END: f32 = 10.0;
    /// The ground of a row that is selected or under the mouse, and of a symbol that can be pressed.
    pub const LIT_CORNER: f32 = 8.5;
    pub const LINE: f32 = 1.0;

    /// The wheel that turns while something is waited for: its size, how many spokes it has, their beginning, end and
    /// width in parts of the size, and how strong the weakest and the strongest are.
    pub const WHEEL: f32 = 22.0;
    pub const SPOKES: usize = 8;
    pub const SPOKE: [f32; 2] = [0.25, 0.445];
    pub const SPOKE_WIDE: f32 = 0.115;
    pub const SPOKE_INK: [f32; 2] = [0.16, 0.58];
    /// Seconds for one turn.
    pub const TURN: f64 = 0.9;

    /// Around what the keyboard would press: distance and line.
    pub const FOCUS: f32 = 2.5;
    pub const FOCUS_LINE: f32 = 2.0;
}

/// Where the phone stands and how large it is.
pub mod place {
    /// Sizes that the keyboard and the menu step through. Dragging a corner reaches everything in between.
    pub const STEPS: [f32; 9] = [0.5, 0.6, 0.7, 0.85, 1.0, 1.15, 1.3, 1.5, 1.75];
    /// The mini window.
    pub const SMALL: f32 = 0.42;
    /// On a laptop the usual size is the largest already. Then «restore» makes this part of it.
    pub const SMALLER: f32 = 0.75;
    /// Distance to the edges of the monitor.
    pub const REST: f32 = 12.0;
    /// Where its middle is the first time, from the right side, in parts of the monitor.
    pub const FROM_RIGHT: f32 = 0.18;
}

/// The iPhone. Sizes are units: its screen is 362.25 of them wide.
pub mod phone {
    use super::{BLACK, Color, Shadow, WHITE};

    pub const SCREEN: f32 = 362.25;
    /// Radius of the screen's corners. iPhones with a home button have square screens; there it is small.
    pub const CORNER: f32 = 37.0;
    pub const CORNER_SQUARE: f32 = 12.0;

    /// Behind a picture that does not fill it.
    pub const GROUND: Color = BLACK;
    /// The fine bright line at its edge, which keeps it visible in front of a black desktop.
    pub const LINE: f32 = 1.0;
    pub const LINE_COLOR: Color = WHITE.alpha(0.30);
    /// The least scaling of the text on it, in parts of the monitor's.
    pub const LEAST_TEXT: f32 = 0.8;

    /// Two shadows as in daylight.
    pub const SHADOWS: [Shadow; 2] = [Shadow { blur: 14.0, down: 12.0, dark: 0.45 }, Shadow { blur: 30.0, down: 12.0, dark: 0.27 }];
    pub const SHADOW: Color = Color { r: 0.0, g: 0.01, b: 0.05, a: 1.0 };
    /// How far they reach beyond the body.
    pub const SHADOW_REACH: f32 = 90.0;

    /// Over the picture: while the connection is interrupted, and when a photo is taken.
    pub const DIM: Color = BLACK.alpha(0.45);
    pub const FLASH: Color = WHITE.alpha(0.92);
}

/// The dot under a finger, in units of the phone.
pub mod touch {
    use super::{BLACK, Color, WHITE};

    pub const SIZE: f32 = 14.0;
    pub const COLOR: Color = WHITE.alpha(0.42);
    /// A brighter middle, in parts of the dot.
    pub const MIDDLE: f32 = 0.72;
    pub const MIDDLE_COLOR: Color = WHITE.alpha(0.34);
    /// The dark line around it.
    pub const EDGE: f32 = 1.2;
    pub const EDGE_COLOR: Color = BLACK.alpha(0.16);
}

/// Files over the phone: the blue edge, and the sheets of paper that fly into the drawer. In units of the phone.
pub mod files {
    use super::{BLACK, Color, Font, Point, Shadow, WHITE, WORKING, Weight, point};

    pub const TINT: Color = WORKING.alpha(0.10);
    /// Width and softness of the glow at the edge, and width of the line. The outer half of both is cut off.
    pub const GLOW: f32 = 16.0;
    pub const GLOW_BLUR: f32 = 9.0;
    pub const GLOW_COLOR: Color = WORKING.alpha(0.60);
    pub const LINE: f32 = 7.0;
    pub const LINE_COLOR: Color = WORKING;

    pub const PAPER: Point = point(60.0, 76.0);
    pub const PAPER_COLOR: Color = WHITE;
    /// This line around it rounds its corners.
    pub const PAPER_ROUND: f32 = 5.0;
    pub const PAPER_CORNER: f32 = 3.0;
    pub const PAPER_SHADOW: Shadow = Shadow { blur: 5.0, down: 3.0, dark: 0.32 };
    pub const FOLD: f32 = 17.0;
    pub const FOLD_COLOR: Color = BLACK.alpha(0.13);
    /// From one sheet to the next, and how many there are at most.
    pub const NEXT: Point = point(7.0, -7.0);
    pub const MOST: usize = 3;
    /// The kind of the file: up to four letters, and longer ones. Then where it stands, in parts of the height, how much
    /// further than the paper it may reach, and how high it is.
    pub const KIND: Font = Font(17.0, Weight::Semibold);
    pub const KIND_LONG: Font = Font(12.5, Weight::Semibold);
    pub const KIND_DARKER: f32 = 0.15;
    pub const KIND_DOWN: f32 = 0.52;
    pub const KIND_BEYOND: f32 = 6.0;
    pub const KIND_HIGH: f32 = 20.0;
}

/// Around what an AI wants to press, in units of the phone.
pub mod frame {
    use super::{ASKING, BLACK, Color};

    pub const AROUND: f32 = 5.0;
    pub const CORNER: f32 = 12.0;
    pub const LINE: f32 = 2.6;
    pub const LINE_COLOR: Color = ASKING;
    pub const GLOW: f32 = 6.0;
    pub const GLOW_BLUR: f32 = 6.0;
    pub const GLOW_COLOR: Color = ASKING.alpha(0.75);
    /// Over everything else.
    pub const BESIDE: Color = BLACK.alpha(0.38);
}

/// Around the screen while an AI works, so that the person sees at a glance who has the iPhone.
pub mod ai {
    use super::{AI_AT_WORK, Color};
    use crate::anim::Time;

    /// A narrow line, all outside of the screen. It stays this wide in pixels on a small phone, and it never pulses.
    pub const LINE: f32 = 2.8;
    pub const LEAST_LINE: f32 = 2.0;
    pub const LINE_COLOR: Color = AI_AT_WORK;
    /// The soft glow that reaches outwards: width, softness and colour of a wide one, and of a close one that keeps
    /// the line bright.
    pub const GLOW: f32 = 22.0;
    pub const GLOW_BLUR: f32 = 9.0;
    pub const GLOW_COLOR: Color = AI_AT_WORK;
    pub const NEAR: f32 = 9.0;
    pub const NEAR_BLUR: f32 = 4.0;
    pub const NEAR_COLOR: Color = AI_AT_WORK;

    /// The glow breathes once in this time, between these strengths. It goes in so many steps a breath: few enough
    /// to cost little, and on something so soft nobody can tell them apart.
    pub const BREATH: Time = 2.0;
    pub const BREATH_STEPS: f64 = 40.0;
    pub const BREATHES: (f32, f32) = (0.45, 1.0);
    /// Without the breath it stands like this.
    pub const STILL: f32 = 0.8;
}

/// The bar above the phone, as wide as it is. Its sizes shrink with a small phone.
pub mod bar {
    use super::Shadow;

    pub const HEIGHT: f32 = 40.0;
    /// Its upper corners, in units of the phone. It goes on behind the phone as far as that one's corners reach.
    pub const CORNER: f32 = 28.0;
    /// A phone that is narrower than this makes everything in the bar smaller.
    pub const FITS: f32 = 287.0;
    pub const SHADOW: Shadow = Shadow { blur: 7.0, down: 6.0, dark: 0.8 };
    /// It comes out from behind the phone, and is there as a whole after this part of the way.
    pub const THERE: f32 = 0.35;

    /// The middle of the first button on the left and of the last on the right, and from one to the next.
    pub const LEFT: f32 = 33.0;
    pub const RIGHT: f32 = 34.0;
    pub const NEXT: f32 = 41.0;
    /// The light on a button.
    pub const LIGHT: f32 = 34.0;
    pub const LIGHT_CORNER: f32 = 10.0;

    pub const MARK: f32 = 20.0;
    pub const HOME: f32 = 19.0;
    pub const APPS: f32 = 20.0;
    pub const CHAT: f32 = 21.0;
    /// Minimize, maximize and close: large enough to read, thin as in every title bar.
    pub const TITLE: f32 = 11.0;
    /// Between a button and its name.
    pub const TIP: f32 = 6.0;
}

/// The menu of the drawer and of the symbol next to the clock.
pub mod menu {
    use super::{Color, Font, Shadow, WHITE, WORKING, Weight};

    pub const CORNER: f32 = 14.0;
    pub const PADDING: f32 = 6.0;
    pub const SHADOW: Shadow = Shadow { blur: 11.0, down: 7.0, dark: 0.55 };
    /// Room around the sheet for its shadow.
    pub const SHADOW_REACH: f32 = 34.0;
    /// To what it belongs to.
    pub const GAP: f32 = 5.0;

    pub const ROW: f32 = 31.0;
    pub const ROW_TOUCH: f32 = 44.0;
    pub const TEXT: Font = Font(14.0, Weight::Medium);
    /// Before a text there is room for a check mark. After it, before and after the keys.
    pub const BEFORE: f32 = 30.0;
    pub const BETWEEN: f32 = 26.0;
    pub const AFTER: f32 = 14.0;
    pub const KEYS: Font = Font(14.0, Weight::Regular);
    pub const KEYS_INK: f32 = 0.5;
    pub const KEYS_INK_LIT: f32 = 0.85;
    pub const CHECK: f32 = 12.0;
    pub const CHECK_AT: f32 = 15.0;

    /// The entry under the mouse.
    pub const LIT: Color = WORKING;
    pub const LIT_INK: Color = WHITE;
    pub const LIT_CORNER: f32 = 9.0;

    /// Between groups: the height of the line's room, how far it ends before the sides, and its strength.
    pub const LINE: f32 = 11.0;
    pub const LINE_SHORTER: f32 = 10.0;
    pub const LINE_INK: f32 = 0.13;
}

/// The drawer at the side of the phone. Sizes are those of the design, and all of them grow together with the phone, but
/// not as far: next to a small phone it stays readable.
pub mod drawer {
    use super::{Font, Point, Shadow, Weight, point};

    /// How large one unit is, in parts of the phone's, and at least and at most in parts of the monitor's scaling.
    pub const UNIT: f32 = 1.15;
    pub const LEAST: f32 = 0.9;
    pub const MOST: f32 = 1.25;
    /// Its middle, in parts of the picture's height.
    pub const MIDDLE: f32 = 0.48;
    /// It goes on so far behind the phone, whose corners are round.
    pub const BEHIND: f32 = 48.0;
    pub const SHADOW: Shadow = Shadow { blur: 9.0, down: 6.0, dark: 0.8 };

    /// Closed: its size, its corners and the arrow on it, and the dot if something is missing.
    pub const GRIP: Point = point(22.5, 47.0);
    pub const GRIP_CORNER: f32 = 12.0;
    pub const GRIP_SIGN: f32 = 10.0;
    pub const GRIP_INK: f32 = 0.72;
    pub const ALERT: f32 = 2.8;
    pub const ALERT_DOWN: f32 = 10.0;

    /// Symbols only: how wide it is, where the first one is, and from one to the next.
    pub const RAIL: f32 = 43.0;
    pub const RAIL_END: f32 = 33.75;
    pub const RAIL_STEP: f32 = 42.5;
    pub const RAIL_LIGHT: f32 = 35.0;

    /// With names, from this width on that a hand has pulled out.
    pub const TOOLS: f32 = 225.0;
    pub const NAMES_FROM: f32 = 110.0;
    pub const CORNER: f32 = 17.0;
    pub const CORNER_LARGE: f32 = 20.0;
    /// Free room beside the phone, and at the outer edge, where the handle is.
    pub const INNER: f32 = 12.0;
    pub const HANDLE: f32 = 19.0;
    pub const HANDLE_NARROW: f32 = 8.0;
    /// Its two lines: where they are in that room, the distance between them, and how wide, high and strong they are.
    pub const HANDLE_AT: f32 = 0.55;
    pub const HANDLE_GAP: f32 = 5.0;
    pub const HANDLE_LINE: f32 = 1.4;
    pub const HANDLE_HIGH: f32 = 19.0;
    pub const HANDLE_INK: f32 = 0.34;
    pub const HANDLE_LIT: f32 = 0.7;

    pub const HEAD: f32 = 40.0;
    pub const HEAD_AT: f32 = 8.0;
    pub const HEAD_SIGN: f32 = 11.0;
    pub const HEAD_SIGN_AT: f32 = 12.0;
    /// How full the battery is, or that only the picture is there.
    pub const STATE: Font = Font(12.5, Weight::Regular);
    pub const STATE_BEFORE: f32 = 4.0;
    pub const ROW: f32 = 32.5;
    pub const ROW_GAP: f32 = 2.7;
    /// Before the first row and after the last one, up to the line.
    pub const ROWS_AFTER: f32 = 2.75;
    pub const BELOW: f32 = 12.0;

    /// What the iPhone plays, with its three buttons.
    pub const SONG_HIGH: f32 = 46.0;
    pub const SONG_LINE: f32 = 17.0;
    pub const SONG_AT: f32 = 8.0;
    pub const SONG: Font = Font(13.5, Weight::Medium);
    pub const ARTIST: Font = Font(12.5, Weight::Regular);
    pub const SONG_SIGN: f32 = 28.0;
    pub const PLAY: f32 = 15.0;
    pub const SKIP: f32 = 15.0;

    /// What it says by itself: how wide it is then and how high at least, where the mark and the text are.
    pub const SAYS: f32 = 262.0;
    pub const NOTE: f32 = 50.0;
    pub const NOTE_MARK: f32 = 19.0;
    pub const NOTE_MARK_AT: f32 = 13.0;
    pub const NOTE_TEXT: f32 = 30.0;
    pub const NOTE_LINE: f32 = 19.0;
    pub const NOTE_ABOVE: f32 = 8.0;
    pub const NOTE_GAP: f32 = 8.0;
    pub const NAME: Font = Font(14.5, Weight::Semibold);
    pub const DOES: Font = Font(13.5, Weight::Regular);
    /// A button there, and a symbol that can be pressed.
    pub const NOTE_BUTTON: f32 = 29.0;
    pub const NOTE_BUTTON_AROUND: f32 = 13.0;
    pub const SIGN: f32 = 28.0;
    pub const NOTE_SIGN: f32 = 12.0;
    /// The dot of something that is missing, in parts of the mark.
    pub const DOT: f32 = 0.22;

    /// A question, which is the widest of all.
    pub const ASKS: f32 = 293.0;
    /// So much of the monitor stays free for it beside the phone.
    pub const ROOM: f32 = ASKS * MOST;
    pub const ASK_SIDE: f32 = 21.0;
    pub const ASK_END: f32 = 27.0;
    pub const ASK_MARK: f32 = 25.0;
    pub const ASK_TEXT: f32 = 44.0;
    pub const ASK_TITLE: f32 = 32.0;
    pub const TITLE: Font = Font(19.0, Weight::Semibold);
    pub const TITLE_HIGH: f32 = 25.0;
    pub const WHO: Font = Font(12.5, Weight::Regular);
    pub const WHO_HIGH: f32 = 16.0;
    pub const ASK_LINE: f32 = 12.0;
    pub const ANSWERS_GAP: f32 = 9.0;
    pub const ASK_BELOW: f32 = 19.0;
    /// Beside a text that goes on.
    pub const SCROLL: f32 = 3.0;
    pub const SCROLL_AT: f32 = 7.0;
    pub const SCROLL_LEAST: f32 = 18.0;

    /// The offer to use the mouse.
    pub const OFFERS: f32 = 223.0;
    pub const OFFER_SIDE: f32 = 20.0;
    pub const OFFER_TOP: f32 = 18.0;
    pub const OFFER_AFTER: f32 = 6.0;
}

/// The frame that a person draws around a text, in units of the phone.
pub mod pick {
    use super::{BLACK, Color, WHITE};

    pub const LINE: f32 = 1.6;
    pub const LINE_COLOR: Color = WHITE;
    pub const CORNER: f32 = 4.0;
    pub const BESIDE: Color = BLACK.alpha(0.32);
}

/// The card above the clock, and what both cards there have in common.
pub mod card {
    use super::{Font, Point, Rect, Shadow, Weight, point, rect};

    pub const WIDTH: f32 = 387.0;
    pub const CORNER: f32 = 24.0;
    pub const SHADOW: Shadow = Shadow { blur: 12.0, down: 8.0, dark: 0.55 };
    /// Room around the card for its shadow.
    pub const SHADOW_REACH: f32 = 40.0;
    /// Distance to the right edge of the monitor and to the taskbar.
    pub const SIDE_OUT: f32 = 21.0;
    pub const FOOT_OUT: f32 = 31.0;
    /// More than the card ever says at once.
    pub const HIGHEST: f32 = 740.0;

    /// The head: logo, name and the line below.
    pub const MARK: f32 = 32.0;
    pub const MARK_AT: Point = point(46.0, 34.0);
    pub const NAME: Font = Font(22.0, Weight::Semibold);
    pub const NAME_AT: Rect = rect(76.0, 14.0, 240.0, 40.0);
    pub const RULE_AT: f32 = 64.0;
    pub const RULE_LEFT: f32 = 32.0;
    pub const RULE_WIDE: f32 = 328.0;
    pub const RULE_INK: f32 = 0.12;

    /// Text that matters less.
    pub const THIN: f32 = 0.58;
    pub const DEVICE: Font = Font(20.0, Weight::Medium);
    pub const DEVICE_AT: Rect = rect(63.0, 78.0, 300.0, 24.0);
    pub const STATE: Font = Font(16.5, Weight::Regular);
    pub const STATE_AT: Rect = rect(63.0, 104.0, 300.0, 22.0);
    pub const DOT: f32 = 7.5;
    pub const DOT_AT: Point = point(40.0, 90.0);
    /// The dot when no iPhone is there.
    pub const DOT_OFF: f32 = 0.34;

    /// Who works, with a sign before it.
    pub const SIGN_AT: Point = point(46.0, 156.0);
    pub const WAVE: f32 = 28.0;
    pub const WAVE_OFF: f32 = 0.32;
    pub const PERSON: f32 = 24.0;
    pub const ASKS: f32 = 14.0;
    pub const ASKS_TEXT: Font = Font(18.0, Weight::Semibold);
    pub const WHO: Font = Font(20.0, Weight::Regular);
    pub const WHO_AT: Rect = rect(76.0, 142.0, 244.0, 28.0);

    /// Who asks, and the question.
    pub const ASKER: Font = Font(14.5, Weight::Medium);
    pub const ASKER_AT: Rect = rect(76.0, 138.0, 244.0, 18.0);
    pub const QUESTION: Font = Font(17.0, Weight::Medium);
    pub const QUESTION_AT: Point = point(76.0, 158.0);
    pub const QUESTION_WIDE: f32 = 244.0;
    pub const QUESTION_LINES: f32 = 4.0;
    pub const QUESTION_AFTER: f32 = 18.0;

    /// The two round buttons: the window, and the bubble. Their middle, their room, how much smaller the light is, and
    /// the size of the symbols.
    pub const OPEN_AT: Point = point(345.0, 34.0);
    pub const TALK_AT: Point = point(345.0, 156.0);
    pub const ROUND: f32 = 44.0;
    pub const ROUND_LIGHT: f32 = 4.0;
    pub const ROUND_CORNER: f32 = 12.0;
    pub const OPEN: f32 = 20.0;
    pub const BUBBLE: f32 = 23.0;
    pub const BUBBLE_OFF: f32 = 0.50;

    /// The large buttons.
    pub const SIDE: f32 = 24.0;
    pub const BUTTONS_TOP: f32 = 195.0;
    pub const BUTTON: f32 = 46.0;
    pub const BUTTON_CORNER: f32 = 12.0;
    pub const BUTTON_GAP: f32 = 14.0;
    pub const BUTTON_TEXT: f32 = 20.0;
    /// Room beside the text, for the symbol, where that is, and its size.
    pub const BUTTON_AROUND: f32 = 28.0;
    pub const ICON_ROOM: f32 = 30.0;
    pub const ICON_AT: f32 = 9.0;
    pub const ICON: f32 = 19.0;
    /// How much a button changes while it is pressed, and under the mouse.
    pub const PRESSED: f32 = 0.16;
    pub const HOVER: f32 = 0.08;
    /// Below the buttons, when nothing follows.
    pub const FOOT: f32 = 25.0;
    /// Around the button that the keyboard would press: distance from a wide and from a round one, and its line.
    pub const RING_WIDE: f32 = -3.0;
    pub const RING_ROUND: f32 = 3.0;
    pub const RING_IS_WIDE: f32 = 60.0;
    pub const RING: f32 = 2.0;

    /// What was said: its distance to the sides, how high it gets before it scrolls, and at least, in lines.
    pub const TALK_SIDE: f32 = 28.0;
    pub const TALK_HIGH: f32 = 176.0;
    pub const TALK_LEAST: f32 = 3.0;
    /// The line above it, where it begins, and the room it needs with and without words.
    pub const TALK_RULE: f32 = 18.0;
    pub const TALK_TOP: f32 = 32.0;
    pub const TALK_ROOM: f32 = 46.0;
    pub const TALK_ROOM_EMPTY: f32 = 16.0;
    pub const PROMPT: Font = Font(14.5, Weight::Regular);
    pub const PROMPT_LINES: f32 = 2.0;
    pub const STEP: Font = Font(15.5, Weight::Medium);
    pub const STEP_LEFT: f32 = 25.0;
    pub const STEP_WAVE: f32 = 15.0;
    pub const STEP_WAVE_ROOM: f32 = 18.0;
    pub const BETWEEN: f32 = 7.0;
    /// How red an answer is that is a problem.
    pub const WRONG: f32 = 0.75;
    /// Letters may reach out of their lines by so much.
    pub const TALK_BEYOND: f32 = 3.0;
    pub const SCROLL: f32 = 3.5;
    pub const SCROLL_AT: f32 = 9.0;
    pub const SCROLL_INK: f32 = 0.28;

    /// The text field. It grows with its text up to so many lines. After that the text scrolls.
    pub const MOST_LINES: u32 = 4;
    pub const LINE: f32 = 22.0;
    /// Size of what is typed and of the answer.
    pub const TEXT: Font = Font(16.0, Weight::Regular);
    /// How strong the hint in the empty field is.
    pub const HINT: f32 = 0.42;
    pub const FIELD: f32 = 44.0;
    pub const FIELD_SIDE: f32 = 20.0;
    pub const FIELD_BELOW: f32 = 20.0;
    pub const FIELD_LINE: f32 = 0.12;
    pub const TEXT_LEFT: f32 = 18.0;
    pub const TEXT_ABOVE: f32 = 11.0;
    pub const TEXT_RIGHT: f32 = 4.0;
    /// The name of the program in the field.
    pub const PROGRAM: Font = Font(14.5, Weight::Semibold);
    pub const PROGRAM_AT: f32 = 5.0;
    pub const PROGRAM_AROUND: f32 = 38.0;
    pub const PROGRAM_TEXT: f32 = 13.0;
    pub const PROGRAM_AFTER: f32 = 7.0;
    pub const PROGRAM_INK: f32 = 0.62;
    pub const PROGRAM_INK_LIT: f32 = 0.95;
    pub const CHEVRONS: f32 = 11.0;
    pub const CHEVRONS_AT: f32 = 14.0;
    /// The round button in the field, with an arrow or a square.
    pub const SEND: f32 = 16.0;
    pub const SEND_ARROW: f32 = 17.0;
    pub const SEND_EMPTY: f32 = 0.18;
    pub const STOP: f32 = 11.0;
    pub const STOP_CORNER: f32 = 2.6;
    /// Around the button for the settings, above the field.
    pub const SETTINGS_ROOM: f32 = 22.0;
}

/// The column beside the phone with the conversation with the AI.
pub mod chat {
    use super::{Font, Shadow, Weight};

    pub const WIDTH: f32 = 330.0;
    /// Free room beside the phone, in units of it: the glow of the orange frame reaches that far.
    pub const GAP: f32 = 34.0;
    /// Beside a phone on its side the column is higher than the phone.
    pub const LEAST_HIGH: f32 = 440.0;
    pub const SHADOW: Shadow = Shadow { blur: 9.0, down: 6.0, dark: 0.8 };
    /// The head with the name of the program and two buttons.
    pub const HEAD: f32 = 52.0;
    pub const TITLE: Font = Font(16.0, Weight::Semibold);
    pub const SIDE: f32 = 16.0;
    pub const TOOL: f32 = 32.0;
    pub const TOOL_SIGN: f32 = 15.0;
    pub const CLOSE_SIGN: f32 = 11.0;
    /// What was said: the person's words in a bubble at the right, those of the AI without one.
    pub const TEXT: Font = Font(14.5, Weight::Regular);
    pub const BUBBLE_SIDE: f32 = 12.0;
    pub const BUBBLE_ABOVE: f32 = 8.0;
    pub const BUBBLE_CORNER: f32 = 15.0;
    /// How much of the width a bubble takes at most.
    pub const BUBBLE_WIDE: f32 = 0.84;
    pub const BETWEEN: f32 = 14.0;
    pub const EMPTY: Font = Font(14.5, Weight::Medium);
}

/// The card for what has come from the iPhone.
pub mod arrival {
    use super::{BLACK, Color, Font, Point, Rect, Shadow, WHITE, Weight, point, rect};

    pub const HEIGHT: f32 = 148.0;
    pub const SIDE: f32 = 20.0;
    /// Between it and the card below.
    pub const GAP: f32 = 14.0;

    /// The little picture, its corners, and the room for it while it is not there yet.
    pub const PICTURE: f32 = 60.0;
    pub const PICTURE_CORNER: f32 = 6.0;
    pub const PICTURE_SHADOW: Shadow = Shadow { blur: 3.0, down: 1.5, dark: 0.30 };
    pub const PICTURE_LINE: Color = BLACK.alpha(0.16);
    pub const EMPTY_WIDE: f32 = 0.76;
    pub const EMPTY_INK: f32 = 0.08;
    /// Several files lie on each other: how many are seen, how much smaller each one makes the picture, how far they lie
    /// apart, how dark the lower ones are, the first one and each further one, and the line around them.
    pub const MOST: usize = 3;
    pub const BELOW_SMALLER: f32 = 5.0;
    pub const BELOW: Point = point(5.0, -5.0);
    pub const BELOW_MIDDLE: Point = point(-2.5, 2.5);
    pub const BELOW_INK: f32 = 0.10;
    pub const BELOW_INK_MORE: f32 = 0.06;
    pub const BELOW_LINE: Color = WHITE.alpha(0.55);

    /// The two lines: from the picture, from the right side, and each with its top and height.
    pub const TEXT_AFTER: f32 = 16.0;
    pub const TEXT_RIGHT: f32 = 44.0;
    pub const NAME: Font = Font(17.0, Weight::Semibold);
    pub const NAME_AT: [f32; 2] = [24.0, 24.0];
    pub const PLACE: Font = Font(14.5, Weight::Regular);
    pub const PLACE_AT: [f32; 2] = [50.0, 22.0];
    pub const PLACE_INK: f32 = 0.58;

    pub const BUTTON: f32 = 40.0;
    pub const BUTTON_GAP: f32 = 12.0;
    pub const BUTTON_BELOW: f32 = 16.0;
    pub const BUTTON_TEXT: f32 = 16.0;
    /// The cross in the corner: its room from the right side, then the light and the cross in it.
    pub const CLOSE_AT: Rect = rect(46.0, 4.0, 42.0, 42.0);
    pub const CLOSE_LIGHT: f32 = 14.0;
    pub const CLOSE: f32 = 13.0;
    pub const CLOSE_INK: f32 = 0.45;
    pub const CLOSE_INK_LIT: f32 = 0.85;
}

/// The screen that says how to connect, and that the iPhone is locked.
pub mod waiting {
    use super::{BLACK, Color, Font, Shadow, WHITE, Weight, rgb};

    /// Text is at least so large, in parts of the monitor's scaling, and at most so much larger than the phone.
    pub const LEAST_TEXT: f32 = 0.85;
    pub const MOST_TEXT: f32 = 1.12;

    /// The three buttons of the window: how far below the upper edge and before the right one the last of them is, from
    /// one to the next, and how large their light and their signs are.
    pub const WINDOW_DOWN: f32 = 29.0;
    pub const WINDOW_RIGHT: f32 = 33.0;
    pub const WINDOW_NEXT: f32 = 40.0;

    /// The drawing: where it may begin, its size, what lies below it, and how much of the room that is left goes above.
    pub const TOP: f32 = 66.0;
    pub const ART: [f32; 2] = [270.0, 245.0];
    pub const ART_AFTER: f32 = 14.0;
    pub const HIGHER: f32 = 0.36;

    /// The words: room for all of them, and each. Words that explain stand below the text.
    pub const WORDS: f32 = 236.0;
    pub const SIDE: f32 = 42.0;
    /// A title that is wider than the room gets smaller.
    pub const TITLE: Font = Font(34.0, Weight::Semibold);
    pub const TITLE_SIDE: f32 = 22.0;
    pub const TITLE_HIGH: f32 = 46.0;
    pub const TEXT: Font = Font(19.8, Weight::Regular);
    pub const TEXT_DOWN: f32 = 12.0;
    pub const HINT: Font = Font(14.0, Weight::Regular);
    pub const HINT_DOWN: f32 = 12.0;

    /// From the bottom: the line that says what is going on, or a button in its place, and the link.
    pub const STATE_UP: f32 = 96.0;
    pub const STATE: Font = Font(16.5, Weight::Regular);
    pub const STATE_HIGH: f32 = 28.0;
    pub const WHEEL: f32 = 28.0;
    pub const WHEEL_AFTER: f32 = 10.0;
    pub const BUTTON: [f32; 2] = [236.0, 40.0];
    pub const LINK_UP: f32 = 42.0;
    pub const LINK: [f32; 2] = [96.0, 34.0];

    /// The code below the text, with a line above it: room for all of it, for the line and for the digits.
    pub const CODE: f32 = 102.0;
    pub const CODE_DOWN: f32 = 18.0;
    pub const CODE_LINE: f32 = 30.0;
    pub const CODE_HIGH: f32 = 50.0;
    /// The code instead of the drawing: each digit and the gap between them.
    pub const DIGIT: Font = Font(44.0, Weight::Semibold);
    pub const DIGIT_SIZE: [f32; 2] = [60.0, 78.0];
    pub const DIGIT_GAP: f32 = 11.0;
    pub const DIGIT_CORNER: f32 = 16.0;

    /// A sign instead of it, and one that is alone in the mini window, in parts of its width.
    pub const SIGN: f32 = 84.0;
    pub const SIGN_SMALL: f32 = 0.34;

    /// The drawing itself, in its own units: the upper right corner of an iPhone with its Control Center open. It is as
    /// large as `ART` and fades on the left and at the bottom.
    pub mod corner {
        use super::{BLACK, Color, Shadow, WHITE, rgb};

        pub const CASE: Color = rgb(0x17171A);
        pub const CASE_EDGE: [Color; 2] = [rgb(0x7D7B80), rgb(0x3A393D)];
        pub const CASE_ROUND: f32 = 56.0;
        pub const FRAME: f32 = 8.0;
        pub const SCREEN: [Color; 2] = [rgb(0x716660), rgb(0xBDB0A6)];
        pub const FADES_LEFT: f32 = 74.0;
        pub const FADES_DOWN: f32 = 62.0;
        /// The middle of the signal and of the battery.
        pub const SIGNAL: [f32; 2] = [166.0, 48.0];
        pub const BATTERY: [f32; 2] = [207.0, 48.0];
        pub const SIGNS: f32 = 26.0;
        /// The button to look for: its middle, its size and that of its sign.
        pub const BUTTON: [f32; 2] = [73.0, 123.0];
        pub const BUTTON_SIZE: f32 = 75.0;
        pub const BUTTON_SIGN: f32 = 44.0;
        pub const BUTTON_COLOR: Color = WHITE;
        pub const BUTTON_INK: Color = rgb(0x007AFF);
        pub const BUTTON_SHADOW: Shadow = Shadow { blur: 7.0, down: 4.0, dark: 0.16 };
        /// Brightness and volume: their left edges, how far they are filled, and what they share.
        pub const SLIDERS: [(f32, f32); 2] = [(123.0, 0.53), (185.0, 0.68)];
        pub const SLIDER: [f32; 3] = [50.0, 86.0, 128.0];
        pub const SLIDER_ROUND: f32 = 23.0;
        pub const SLIDER_GROUND: Color = WHITE.alpha(0.26);
        pub const SLIDER_FILL: Color = WHITE.alpha(0.93);
        pub const SLIDER_SIGN: f32 = 27.0;
        pub const SLIDER_SIGN_UP: f32 = 29.0;
        pub const SLIDER_INK: Color = rgb(0x86807D);
        /// Whatever lies below the button.
        pub const REST: [f32; 4] = [-20.0, 174.0, 130.0, 58.0];
        pub const REST_COLOR: Color = BLACK.alpha(0.10);
    }

    /// The iPhone is locked: its last picture out of focus, a lock and two texts, measured from the middle.
    pub const LOCKED_BLUR: f32 = 26.0;
    /// Larger than the screen: at its own border the blur would let the sharp picture shine through.
    pub const LOCKED_BEYOND: f32 = 1.3;
    pub const LOCKED_DIM: Color = BLACK.alpha(0.50);
    pub const LOCKED_INK: Color = WHITE;
    pub const LOCKED_ICON: f32 = 46.0;
    pub const LOCKED_ICON_UP: f32 = 62.0;
    /// Alone in the mini window, in parts of the screen's width.
    pub const LOCKED_ICON_SMALL: f32 = 0.26;
    pub const LOCKED_SIDE: f32 = 26.0;
    pub const LOCKED_TITLE: Font = Font(20.0, Weight::Semibold);
    pub const LOCKED_TITLE_AT: [f32; 2] = [-18.0, 28.0];
    pub const LOCKED_TEXT: Font = Font(15.0, Weight::Regular);
    pub const LOCKED_TEXT_AT: [f32; 2] = [16.0, 60.0];
    pub const LOCKED_TEXT_INK: f32 = 0.78;
}

/// The dot on the symbol next to the clock, in parts of the symbol.
pub mod symbol {
    pub const DOT: f32 = 0.24;
    pub const GAP: f32 = 0.08;
}

/// The main window. Its sizes come from the design pictures.
pub mod home {
    use super::{BLACK, Color, Font, READY, Shadow, Surface, WHITE, Weight, rgb};

    /// The window the first time, and at least.
    pub const SIZE: (f32, f32) = (960.0, 600.0);
    pub const LEAST: (f32, f32) = (760.0, 520.0);
    /// The part at its left with the pages, in parts of the width, at least and at most.
    pub const SIDE: f32 = 0.222;
    pub const SIDE_LIMITS: [f32; 2] = [200.0, 236.0];
    /// The content begins so far beside it and ends so far before the right edge.
    pub const LEFT: f32 = 27.0;
    pub const RIGHT: f32 = 24.4;
    /// More the content does not take. In a larger window it stands in the middle.
    pub const WIDEST: f32 = 1040.0;

    /// The colours of the window.
    #[derive(Clone, Copy, Debug, PartialEq)]
    pub struct Colors {
        /// Over the blurred desktop, at the top left and at the bottom right, and instead of both without transparency.
        pub side: [Color; 2],
        pub side_solid: Color,
        pub ground: Color,
        pub line: Color,
        pub ink: Color,
        /// Texts that explain others.
        pub soft: Color,
        /// The one main thing on a page, and what is chosen.
        pub main: Color,
        pub on_main: Color,
        /// A text that leads somewhere.
        pub link: Color,
        /// Buttons for everything else.
        pub quiet: Color,
        pub field: Color,
        /// Under the mouse and pressed.
        pub hover: Color,
        pub pressed: Color,
        /// It is there, and it is not.
        pub there: Color,
        pub missing: Color,
        /// Around small pictures and behind the preview of a file.
        pub paper: Color,
        pub shadow: f32,
    }

    pub const LIGHT: Colors = Colors {
        side: [Color { r: 0.90, g: 0.84, b: 0.81, a: 0.58 }, Color { r: 0.86, g: 0.84, b: 0.87, a: 0.58 }],
        side_solid: rgb(0xE2DCDC),
        ground: rgb(0xF7F5F8),
        line: rgb(0xDCDAE0),
        ink: BLACK,
        soft: rgb(0x5C5B61),
        main: rgb(0x007AFF),
        on_main: WHITE,
        link: rgb(0x0064E0),
        quiet: rgb(0xE3E1E5),
        field: rgb(0xE8E3E2),
        hover: BLACK.alpha(0.045),
        pressed: BLACK.alpha(0.10),
        there: rgb(0x33CE10),
        missing: rgb(0xB4B2B9),
        paper: WHITE,
        shadow: 1.0,
    };

    pub const DARK: Colors = Colors {
        side: [Color { r: 0.16, g: 0.15, b: 0.15, a: 0.74 }, Color { r: 0.12, g: 0.12, b: 0.15, a: 0.74 }],
        side_solid: rgb(0x26262A),
        ground: rgb(0x1C1C1F),
        line: rgb(0x37373C),
        ink: rgb(0xF5F5F7),
        soft: rgb(0xA6A6AD),
        main: rgb(0x0A84FF),
        on_main: WHITE,
        link: rgb(0x4DA3FF),
        quiet: rgb(0x3A3A3F),
        field: rgb(0x2D2D31),
        hover: WHITE.alpha(0.06),
        pressed: WHITE.alpha(0.13),
        there: READY,
        missing: rgb(0x6C6C73),
        paper: rgb(0x2A2A2E),
        shadow: 1.6,
    };

    /// The same out of the colours of a theme with high contrast.
    pub fn contrast(surface: &Surface) -> Colors {
        let (ground, ink) = (surface.solid, surface.ink);
        Colors {
            side: [ground; 2],
            side_solid: ground,
            ground,
            line: ink,
            ink,
            soft: ink,
            main: surface.pressed,
            on_main: surface.ink,
            link: ink,
            quiet: ground,
            field: ground,
            hover: surface.hover,
            pressed: surface.pressed,
            there: ink,
            missing: ink,
            paper: ground,
            shadow: 0.0,
        }
    }

    /// The three buttons of the window, as wide as Windows makes them.
    pub const BUTTON: (f32, f32) = (46.0, 38.0);
    pub const BUTTON_SIGN: f32 = 11.4;
    /// Below them the window is moved by its ground, down to here.
    pub const HEAD: f32 = 58.0;

    /// The logo and the name beside it, by their middle.
    pub const LOGO: f32 = 36.0;
    pub const LOGO_AT: (f32, f32) = (42.9, 46.6);
    pub const BRAND: Font = Font(21.0, Weight::Semibold);
    pub const BRAND_LEFT: f32 = 74.7;
    /// The pages below: the middle of the first one, and how far apart they are.
    pub const PAGE: Font = Font(15.6, Weight::Regular);
    pub const PAGES_DOWN: f32 = 110.9;
    pub const PAGES_APART: f32 = 42.5;
    pub const PAGE_HIGH: f32 = 37.6;
    pub const PAGE_SIDE: f32 = 9.6;
    pub const PAGE_CORNER: f32 = 8.0;
    pub const PAGE_SIGN: f32 = 22.0;
    pub const PAGE_SIGN_AT: f32 = 36.2;
    pub const PAGE_TEXT: f32 = 63.6;
    /// The settings stand at the bottom.
    pub const LAST_UP: f32 = 36.3;

    /// The lines of signs, and of everything that is only drawn as an outline.
    pub const SIGN_LINE: f32 = 1.5;
    /// Around what the keyboard has reached.
    pub const FOCUS_LINE: f32 = 2.0;
    pub const FOCUS_GAP: f32 = 3.0;

    pub const TITLE: Font = Font(28.0, Weight::Semibold);
    pub const TITLE_DOWN: f32 = 33.5;
    /// The way back to the page before, and the name of this one.
    pub const CRUMB: Font = Font(20.6, Weight::Regular);
    pub const CRUMB_HERE: Font = Font(20.6, Weight::Semibold);
    pub const CRUMB_CHEVRON: f32 = 15.0;
    /// Names of things, larger than everything else.
    pub const NAME: Font = Font(35.0, Weight::Semibold);
    pub const NAME_SMALLER: Font = Font(22.4, Weight::Regular);
    pub const SAID: Font = Font(20.4, Weight::Regular);
    pub const KIND: Font = Font(18.0, Weight::Regular);

    pub const ROW: Font = Font(17.2, Weight::Regular);
    pub const ROW_NAME: Font = Font(17.0, Weight::Medium);
    pub const ROW_STATE: Font = Font(16.3, Weight::Regular);
    pub const ROW_HINT: Font = Font(14.0, Weight::Regular);
    pub const ROW_HIGH: f32 = 48.7;
    pub const ROW_SIGN: f32 = 24.0;
    pub const ROW_SIGN_AT: f32 = 23.7;
    pub const ROW_TEXT: f32 = 59.4;
    pub const ROW_STATE_RIGHT: f32 = 14.0;
    pub const ROW_CORNER: f32 = 6.0;
    pub const DOT: f32 = 5.2;
    pub const DOT_BEFORE: f32 = 15.4;
    pub const CHEVRON: f32 = 14.0;
    /// Rows with a second line.
    pub const ROW_HIGHER: f32 = 58.0;

    pub const SMALL_TEXT: Font = Font(14.3, Weight::Regular);
    pub const HEADING: Font = Font(17.4, Weight::Semibold);

    /// Buttons by their height. The main one stands alone, all others are lower.
    pub const MAIN: Font = Font(17.0, Weight::Regular);
    pub const MAIN_HIGH: f32 = 35.0;
    pub const MAIN_CORNER: f32 = 10.0;
    pub const PILL: Font = Font(15.6, Weight::Regular);
    pub const PILL_HIGH: f32 = 30.0;
    pub const PILL_CORNER: f32 = 7.5;
    pub const PILL_SIDE: f32 = 16.0;
    pub const PILL_SIGN: f32 = 17.0;
    pub const PILL_SIGN_GAP: f32 = 9.0;
    pub const ROUND: f32 = 16.8;
    pub const SWITCH: (f32, f32) = (42.0, 25.0);
    pub const SWITCH_LARGE: (f32, f32) = (56.0, 33.0);
    pub const SWITCH_KNOB: f32 = 2.4;
    pub const SWITCH_SHADOW: Shadow = Shadow { blur: 1.6, down: 0.8, dark: 0.28 };

    /// «My iPhone»: the live picture, from the top of the window and by its height, and the texts beside it.
    pub const LIVE_TOP: f32 = 75.3;
    pub const LIVE_HIGH: f32 = 258.0;
    pub const LIVE_AT: f32 = 113.3;
    pub const LIVE_WIDE: f32 = 131.0;
    /// Its corner, in parts of its width.
    pub const LIVE_CORNER: f32 = 0.136;
    pub const LIVE_SHADOWS: [Shadow; 2] = [Shadow { blur: 3.0, down: 1.5, dark: 0.20 }, Shadow { blur: 9.0, down: 7.0, dark: 0.26 }];
    pub const LIVE_TAB: (f32, f32) = (15.0, 30.0);
    pub const LIVE_TEXT: f32 = 226.5;
    /// The rows begin here, in a window of the usual height. In a lower one the picture gets smaller.
    pub const ROWS_TOP: f32 = 354.2;
    /// What stands below the rows.
    pub const LINK_DOWN: f32 = 42.8;

    /// «Mouse and Keyboard»: from the middle of the content.
    pub const SETUP_MIDDLE: f32 = 12.0;
    pub const NUMBER: (f32, f32) = (23.0, 22.4);
    pub const NUMBER_CORNER: f32 = 5.5;
    pub const NUMBER_FONT: Font = Font(14.0, Weight::Medium);
    pub const STEP: Font = Font(18.0, Weight::Regular);
    pub const STEP_TEXT: f32 = 49.5;
    pub const WAITS: Font = Font(16.6, Weight::Regular);

    /// «Files»
    pub const FILES_HEAD: Font = Font(13.6, Weight::Regular);
    pub const FILES_TOP: f32 = 97.0;
    pub const FILE_HIGH: f32 = 41.3;
    pub const FILE_LIT: f32 = 39.4;
    pub const FILE: Font = Font(16.8, Weight::Regular);
    pub const FILE_PICTURE: (f32, f32) = (35.0, 28.0);
    pub const FILES_FOOT: f32 = 53.7;
    pub const PREVIEW_CORNER: f32 = 7.0;
    /// A preview is at least so high; the list gets the rest.
    pub const PREVIEW_LEAST: f32 = 150.0;

    /// «Skills»
    pub const TILE: f32 = 83.5;
    pub const TILE_CORNER: f32 = 0.235;
    pub const TILE_SMALL: f32 = 36.0;
    pub const TILES: [[Color; 2]; 6] = [
        [rgb(0x4FD3A9), rgb(0x0E9A78)],
        [rgb(0x6FB6FF), rgb(0x1E6FE6)],
        [rgb(0xFFC061), rgb(0xF08A12)],
        [rgb(0xA99BFF), rgb(0x6A54E0)],
        [rgb(0xFF9A8A), rgb(0xE2524E)],
        [rgb(0x9AA6BA), rgb(0x5D697F)],
    ];
    pub const INPUT_LABEL: f32 = 9.6;
    pub const INPUT_AT: f32 = 170.0;
    pub const INPUT_HIGH: f32 = 34.2;
    pub const INPUT_SIDE: f32 = 12.6;
    pub const FLOW_HIGH: f32 = 41.0;
    pub const FLOW_SIGN: f32 = 22.0;

    /// A message at the lower edge of the content, for so long.
    pub const MESSAGE: Font = Font(15.0, Weight::Regular);
    pub const MESSAGE_HIGH: f32 = 34.0;
    pub const MESSAGE_FOR: f64 = 7.0;
    /// Light under the mouse, a page that comes, and a list that rolls.
    pub const LIGHT_UP: f32 = 0.10;
    pub const TURNS: f32 = 0.14;
    pub const ROLLS: f32 = 0.13;
    pub const TURNS_RISES: f32 = 6.0;
    /// The marks around a thing that waits, turns per second.
    pub const WAITING: f32 = 0.9;
}
