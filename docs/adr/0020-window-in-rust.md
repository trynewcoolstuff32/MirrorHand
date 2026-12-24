# 20. The window in Rust

Status: accepted, 2026-12-23. Checked on a laptop with Windows 11, at 125 % and 200 % scaling, with drawn pictures and a played iPhone. Not yet checked with a real iPhone, with fingers on a touch screen, with a pen or on Windows 10.

## Context

Until now, the picture of the iPhone is the window of UxPlay: a video window with a title bar that knows no touches. The new window should feel like Apple's own: the phone floats on the desktop and can be used like the one in the hand. A new picture has to be on the monitor within one refresh. As long as the picture stands still, the window should cost nothing.

A web view or a GUI toolkit draws through a queue of its own, needs 50 MB or more, and gives no control over touch, focus and the desktop behind the window.

## Decision

- `app/` is a Rust program on five crates: `windows`, `windows-core`, `windows-numerics`, `serde` and `serde_json`. Everything visible is drawn by itself with Direct2D and DirectWrite.
- All behaviour lies in `App` (`src/app/`), which knows no window and no clock. Events and the time go in. Places, looks and commands come out. A look is a plain value: a window is drawn again only if its look differs from the last one.
- The same code draws into windows and into PNG files (`--render`). Tests and people can look at every state without a window.
- Every number of the design is in `theme.rs`: colours, sizes, corners, letters, and how long movements take. The files that draw have none of their own, so the look can change without the code. Texts are in `words.rs`, the shapes of the symbols in `icons.rs`.
- Several windows instead of one: shadow, stage, phone, bar, drawer and menu, and four more for the cards above the clock. Windows gives a click to the window under it, so the shadow lets clicks through and the phone does not. The stage is there only while the phone changes its size. A window that changes its size with every picture would tremble.
- Phone, shadow and stage go through DirectComposition, bar, drawer and menu through Windows.UI.Composition. Only the latter shows the blurred desktop behind a window.
- A new picture of the iPhone is drawn and handed over at once, and replaces one that still waits for the monitor. Everything else waits until the monitor has taken the last picture, and small changes such as the dot under the finger go with the next picture of the iPhone.
- Pictures come from shared memory. The window compares cheaply before it draws, because the iPhone repeats equal pictures up to 37 times per second.
- Touches, keys and buttons pass one gate: `operable`. It is open only while the shared memory says that a live picture runs. On the lock screen, every digit from a keyboard counts as an attempt at the passcode.
- A command that is not a movement is never sent twice. If the connection breaks before the answer comes, the window says that it does not know.
- The bar with the three buttons of every window lies above the phone, never in the picture, and comes only at the upper edge. So it takes no touch that is meant for the status bar or for what is pulled down from there.
- A click on the line at the lower edge of a phone without a home button means Home: the lowest 2 % of the height, in the middle third. Nothing is sent while it is only pressed, and as soon as it moves it is the swipe from there. The buttons of apps lie above this strip.
- The margin around the picture belongs to the edge gestures of iOS. So only the corners change the size of the phone.
- A desktop that no monitor shows (`MIRRORHAND_DESK`) lets the tests run the real program while somebody works at the PC.

## Consequences

- One file without a runtime. Every pixel is our own work, also what a toolkit would bring: text fields, lists, scroll bars.
- What a screen reader finds has to be offered by hand.
- `unsafe` calls into Windows are needed in the modules that talk to it (`window`, `gpu`, `canvas`, `frames`, `text`, `png`). The behaviour has none.

## Limits

- From the shared memory to the next refresh of the monitor a picture takes about 1 ms and the rest of the running refresh. What the window manager and the panel add is not measured.
- Which landscape side is up cannot be read from the picture. The state from the control port may say it (`turned`: `left` or `right`), then all touches follow it. Until then F12 turns them round. The way for the left was measured on an iPhone, the one for the right is assumed to be its mirror image.
- iOS has no key for the Control Center. Ctrl+4 makes the swipe from the upper right corner. For an iPhone with a home button it goes up from the lower edge, which nobody has tried yet.
- Windows shows the blurred desktop only from Windows 11 on. Before that, bar, drawer and menu are opaque.
- A click in the margin beside the phone does nothing, and does not reach the window behind it either. The margin is 18 px wide.
- WM_POINTER messages cannot be sent from another program. Their way is tested inside of the program, and by hand with injected touches.
- The coverage of the Rust code is not measured: `llvm-cov` is not part of the toolchain in use.
