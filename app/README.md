# The window of MirrorHand

The mirrored iPhone as an object on the Windows desktop: the phone, a bar above it, a drawer with tools beside it, and a card above the clock. It is a program of its own, written in Rust. It starts the Python service, watches it and ends it. Pictures come from the AirPlay part through shared memory. Touches and keys go to the Bluetooth part through a port on this PC. Files, texts and prompts go to the [local API](../docs/API.md). The reasons are in [decision 20](../docs/adr/0020-window-in-rust.md).

## Build

You need Rust 1.90 or newer with the GNU toolchain and `windres`. In the UCRT64 shell of [MSYS2](https://www.msys2.org), where `C:\` is called `/c/`:

```
pacman -S mingw-w64-ucrt-x86_64-rust
cd /c/Users/YOUR-NAME/MirrorHand/app
cargo build --release --locked
```

In another shell, put `C:\msys64\ucrt64\bin` first in `PATH`. For a program that others get, set `RUSTFLAGS=--remap-path-prefix=<your user folder>=~` as `installer/build.py` does: otherwise it contains the name of your account in the places of errors. The result is `target/release/mirrorhand.exe`, one file. It runs without MSYS2: `objdump -p` lists only libraries that belong to Windows.

## Try it without an iPhone

```
cargo build && cargo run --example play
```

This opens the real window and plays the other parts of MirrorHand, with a port, a folder and a memory of its own. It never reaches an iPhone. Type a word and Enter; what the window sends is printed.

| Word | What the window gets |
| --- | --- |
| `waiting`, `first`, `pin`, `connecting` | no picture yet: an iPhone that was here before, the first one ever, one that asks for the code, one that connects |
| `live`, `moving`, `turned` | a drawn home screen: still, 60 times per second, in landscape |
| `video` | only a video, in the shape of a television |
| `lost`, `asleep` | the connection breaks, the iPhone locks itself |
| `ready`, `ai`, `thinks`, `asks`, `human`, `offline` | the states of the Bluetooth part |
| `both`, `one`, `none` | which AI programs there are to write to |
| `photo`, `text`, `notice` | a picture or a text arrives from the iPhone, or a notification |
| `back` | a message with a button: the iPhone is near again. It appears only while the picture is missing |
| `end` | closes the window |

## Look at one moment

```
mirrorhand.exe --render <scene> <file.png> [--scale 1.5] [--size 0.8] [--dark] [--german] [--picture screen.png] [--desk wallpaper.png]
```

This draws a scene into a PNG file, with the same code as the window and without opening one. A wrong name lists the scenes.

## Change the look

`src/theme.rs` holds every number of the design. A change there needs no change anywhere else.

| Section of `theme.rs` | What it decides | Drawn in |
| --- | --- | --- |
| at the top | colours of the states, and the surfaces of bar, menu and cards, light and dark | everywhere |
| `font` | typeface, weights, spacing of the letters | `text.rs` |
| `motion` | how long everything takes, and how much it swings | `app/` |
| `place` | steps of the size, mini window, distance to the edges of the monitor | `place.rs` |
| `phone`, `touch`, `frame`, `files` | edge and shadow, dot under the finger, frame of a question, files on their way | `phone.rs`, `app/view.rs` |
| `bar`, `menu`, `drawer`, `pick` | bar with the buttons, menus, the drawer, the frame around a text | the file of that name |
| `card`, `arrival` | the card above the clock, and the one for what comes from the iPhone | the file of that name |
| `waiting` | how to connect, the code, the lock screen | `waiting.rs` |
| `symbol` | dot on the symbol next to the clock | `window/symbol.rs` |

The shapes of the symbols and of the logo are in `src/icons.rs`, all texts in `src/words.rs`. How long a notice stays, and how close a click has to be, is behaviour and stays with the code in `src/app/`.

The scenes show the result. Some tests know places and sizes, for example where a button is, and may need the new ones.

## Test

```
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

`tests/window.rs` starts the real program on a desktop that no monitor shows, so the tests do not disturb anybody. They need a graphics card or the software renderer of Windows (WARP).

A lost graphics card is tested twice. `tests/all/gpu.rs` takes a real device away, one that belongs to WARP and to the test alone. `tests/window.rs` tells the debug build in which step it shall fail, and the windows have to come back.

## Measure

```
cargo build --release --features times --bin mirrorhand --example measure
target/release/examples/measure.exe target/release/mirrorhand.exe 60 times.txt
```

This runs the program for a minute on a desktop that no monitor shows, with drawn pictures and a played hand. It prints how much of a processor core the window takes, how long each picture needs from the shared memory to the next refresh of the monitor, and how old the place of the hand is when a command goes out. The feature `times` is only for this: it notes the time of every step. The refresh is calculated, not seen on a monitor.

## Operate the iPhone

| On the PC | On the iPhone |
| --- | --- |
| click, drag | touch, swipe |
| right click | long press at once |
| middle click, click on the line at the lower edge | Home Screen |
| wheel, two fingers on the touchpad | scroll |
| Shift and wheel | scroll sideways |
| Ctrl and wheel, spread two fingers on the touchpad | zoom |
| fingers and pen on a touch screen | the same fingers |
| start up to 24 px beside the picture | swipe from the edge: back, Home Screen, Control Center |
| keyboard | the same keys, Ctrl is Cmd |

| Keys | Effect |
| --- | --- |
| Ctrl 1, Ctrl 2, Ctrl 3, Ctrl 4 | Home Screen, App Switcher, search, Control Center |
| F4, F5, F6 | lock, volume down, volume up |
| Ctrl +, Ctrl −, Ctrl 0, Ctrl 9 | larger, smaller, original size, as large as possible |
| Ctrl V | pastes what is in the clipboard of Windows: text, pictures, files |
| Ctrl Shift C | copies on the iPhone and brings it into the clipboard of Windows |
| Ctrl Shift S | keeps a screenshot in the pictures of Windows |
| F9 | the drawer for the keyboard: arrows, Enter, Esc |
| Ctrl K | the chat with the AI beside the phone |
| F12 | the other landscape side is up |
| Alt I, everywhere | show or hide the window |

The keys for the Home Screen, the App Switcher, search, lock, volume and the window can be changed in the settings.

While an AI uses the iPhone, an orange frame lies around the phone. The settings of the main window turn it off, see [decision 49](../docs/adr/0049-orange-frame-while-an-ai-works.md).

Ctrl K or the speech bubble in the bar opens a chat with Claude or Codex beside the phone. While the keyboard is in its field, no key goes to the iPhone; Esc or a click on the picture gives it back. The card above the clock shows the same conversation, see [decision 50](../docs/adr/0050-chat-beside-the-phone.md).

The drawer at the side of the phone has the tools. Click its handle, or pull it: first come the symbols, then their names. What MirrorHand has to say or to ask comes out there too. The reasons are in [decision 47](../docs/adr/0047-drawer-beside-the-phone.md).

The bar above the phone appears when the mouse goes to the upper edge, or after a tap right above the picture. At its left end are the main window, Home and the App Switcher, at its right end the three buttons of every window: minimize, maximize or restore, close. A double click on the bar also changes between large and before. Closing ends the program, as Alt F4 does.

Files that are dropped on the phone go to the iPhone. Drag the bar to move the window and a corner of the phone to change its size. The edges between the corners belong to the swipes.

Nothing is sent without a live picture. On the lock screen, every digit from a keyboard counts as an attempt at the passcode.

## Environment

| Variable | Meaning | Default |
| --- | --- | --- |
| `MIRRORHAND_HOME` | folder with `token`, `api.json`, `settings.json` (shared by all parts), `window.json` (place and size) and `window.log` | `.mirrorhand` in the user profile |
| `MIRRORHAND_CONTROL` | port of the Bluetooth part | 8765 |
| `MIRRORHAND_SERVICE` | command that starts the service | `python\\python.exe -m mirrorhand` beside the program, if it is there |
| `MIRRORHAND_FRAMES` | name of the shared memory | `Local\MirrorHandFrames` |
| `MIRRORHAND_CALM` | `1`: the glow of the orange frame stands still, as on a weak PC | still only on a weak PC or from afar |
| `MIRRORHAND_DESK` | `x,y,width,height,scale` of a desktop that no monitor shows: no taskbar button, no shortcut | the real monitors |

What people type or see is never written to a file. With `--background` only the symbol next to the clock appears.

`window.log` says how each run went, one line for each event:

| Line | Meaning |
| --- | --- |
| `started, version …`, `ended` | an orderly run |
| `the last run broke off: …` | the run before has no `ended`: it was stopped from outside, for example by `Stop-Process`, or it crashed |
| `stopped by an error in <file>:<line>: …` | a mistake in this program; the words end where something is quoted |
| `crashed with <code> in <file>+<offset>` | a library touched memory that is not its own |
| `graphics: …`, `graphics: built anew` | the graphics card was lost and is back |
| `the PC slept for … min` | |

Windows ends some crashes without asking the program first, for example a damaged heap. Then only `the last run broke off` remains.

## How it is put together

| Module | Task |
| --- | --- |
| `window/` | the only part with real windows: messages, surfaces, the loop that waits for whatever comes first |
| `app/` | everything the window does, without a window: events and the time go in, places, looks and commands come out |
| `frames`, `control`, `api`, `service` | shared memory with the pictures, port of the Bluetooth part, local API, the process of the service |
| `touch`, `keys` | from mouse, wheel and fingers to touches; from Windows keys to a physical keyboard |
| `phone`, `bar`, `drawer`, `menu`, `waiting`, `card`, `chat`, `arrival` | what is drawn |
| `content`, `shell` | the clipboard, dropped files, Downloads and pictures of Windows |
| `canvas`, `gpu`, `text`, `icons`, `theme`, `anim`, `geometry` | drawing helpers, all numbers of the design (`theme`), springs |
| `place`, `settings`, `shared`, `words`, `log`, `clock` | monitors, memory of the window, settings of all parts, German and English, diary, time |
| `render`, `png` | scenes as files |
