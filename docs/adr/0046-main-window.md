# 46. The main window

Status: accepted, 2026-12-24

## Context

The window with the iPhone shows the iPhone and nothing else. Files, skills, the access of AI programs, the history and the settings were pages in the browser. For a person who has never seen a terminal that is a second world with another look, and it opens slowly.

The pictures in [docs/desktop](../desktop/README.md) show one window for all of this, with a list at its left and one page at a time.

## Decision

- The main window is part of the same program, in Rust, and is drawn like the rest: Direct2D, the letters of Windows, and symbols of our own.
- It is a window like every other for Windows: `WS_OVERLAPPEDWINDOW` without the drawn title bar. Moving, sizing, laying it beside others, Alt+F4 and the menu of the title bar come from Windows. The middle button answers `HTMAXBUTTON`, so Windows 11 shows its layouts over it.
- Its left part shows the blurred desktop, through the same `Windows.UI.Composition` as the bar and the card. Without transparency, or with high contrast, it has a solid colour.
- `src/home` is the whole window without a window: places in, a picture and wishes out. Tests press its buttons without a monitor. `src/window/home.rs` is the part with Windows.
- It has a thread of its own, with its own graphics device and its own connection to the service. Nothing it does can hold up a picture of the iPhone or a touch. While Windows moves the window or a dialog is open, a timer keeps it alive.
- MirrorHand starts with the iPhone alone, because the mirror is the daily place of work. This window comes when somebody asks for it.
- It opens and closes without the window of the iPhone. Closing it ends nothing. It remembers its place in `main-window.json`.
- The small live picture is taken over at most 30 times a second, and only while its page is seen.
- Files are shared with the share choice of Windows (`IDataTransferManagerInterop`). Windows never says whether a file has arrived, so the window does not either.
- What the main window does not have, such as the diagnosis and the editor of a skill, still opens in the browser.

## Consequences

- «Open MirrorHand» and «Settings» in the menus open this window. `--page=files` opens it from outside. The other names are `phone`, `input`, `skills`, `access`, `history` and `settings`.
- The program takes some more memory while the window is open. When it is closed everything of it is gone.
- Two connections to the service come from one program.

## Limits

- Programs that read the screen aloud hear nothing of its content yet. The window knows the names of all its parts, but it does not hand them to Windows.
- With a taskbar that hides itself, a window that fills the monitor covers the edge at which the taskbar would come.
- The names and descriptions of the skills that come with MirrorHand are English, also in a German window.
