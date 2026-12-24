# 9. Touch screen and keyboard instead of a mouse

Status: accepted, 2026-12-23. Replaces decisions 4 and 6. Measured on one iPhone 14 Plus with iOS 26.

## Context

Version 1 moved a mouse pointer over the iPhone.

- iOS does not say where the pointer is, so MirrorHand looked for it in the picture ([decision 4](0004-pointer-in-the-picture.md)). A tap took 1.2 s, the first one 3 s and more. On dark buttons the pointer could not be seen.
- A pointer needs AssistiveTouch. As soon as that is on and a device is a keyboard and a mouse at once, iOS loses Cmd, Shift and Option of this keyboard. Capital letters went through Caps Lock, symbols through the keyboard on the screen, and shortcuts did not work at all.
- A mouse is one finger. Nobody can zoom with it.

[IceScreen Touch](https://github.com/shinplaster/IceScreenTouch) (MIT) has shown that iOS takes a Bluetooth touch screen as real touches if Zoom is on.

## Decision

- For the iPhone, the PC is a keyboard, a remote control for Home, volume, brightness and lock, and a touch screen for two fingers. There is no mouse any more. The code is in `mirrorhand/bluetooth.py` and `mirrorhand/hands.py`.
- A touch names its place, from 0 to 10,000 in both directions. Nothing has to be found or measured before it.
- On the iPhone, Zoom has to be on, AssistiveTouch off and Full Keyboard Access off. Without Zoom, iOS ignores the touch screen without a word. That is why the guide and the doctor name this setting first.
- Apps open through the search of the iPhone, with Cmd+Space and the name. Cmd+H leads to the home screen.
- Reports follow each other in the rhythm of the gesture. Whoever waits for the answer of Windows before lifting the finger turns a tap into a long press on a busy PC.
- A text goes out in groups of about eight reports. At the end of each group no key is down, and the next one starts when it has arrived. So iOS repeats no key while others are on their way.
- A finger that stops a page keeps trembling a little while it rests. For iOS, silence means that it goes on as fast as before.
- Before each gesture go reports that say «nothing is down». MirrorHand begins as soon as one of them takes less than 80 ms, at the latest after 1.5 s.
- Whatever goes wrong in between: at the end of a gesture no finger is down and no key is held.

## Consequences

- 64 of 64 touches on a web page hit their target, with a median error of 0.12 points and 0.33 at most. From the command to the touch it took 54 to 62 ms, on a PC with nothing else to do.
- A tap lasts 50 ms. Web pages took 20 of 20 taps of 20 ms, but a switch of iOS missed 4 of 26 of them, and 1 of 20 of 30 ms. From 40 ms on it missed none of 58.
- 32 of 32 texts arrived in Safari without an error, 56 to 106 characters per second. That was before texts went out in groups, and has not been measured again since.
- With 90 to 100 % load on the PC, 18 of 18 scroll gestures stopped where they should. Before the finger trembled and none of its last places was left out, it was 4 of 12.
- A page follows a finger only from the first place on that iOS notices. A roll that should move a page by 556 points moved it by 518, 481, 446, 413, 380, 349 or 320 points, which is the whole way without the first one to seven places of the finger. So a tap on a point after `scroll down; scroll up` hit a text field instead of a button. Now the finger sets out with a step of 16 units, waits until that has arrived, at most 0.1 s, and stays there for 48 ms. A drawn iPhone that loses the same distances then rolls the whole way to within 8 units. Not yet measured again on a real one.
- Opening an app through the search worked 9 of 9 times. The screen was still after 1.45 to 2.2 s.
- PC and iPhone must use the same keyboard layout, see [decision 26](0026-keyboard-layouts.md).
- Who comes from version 1 has to change two settings and pair again, because iOS keeps the old description of the device. Each later change of `REPORT_MAP` can force that once more.

## Limits

- On a fully busy PC a report takes 0.1 to 0.8 s instead of 2 to 14 ms. A key then stays down for too long and iOS repeats it, or a tap becomes a long press. MirrorHand cannot prevent that. It notices it, reads typed text back and tells the AI that the PC is too busy.
- 2 of 12 rolls on the same evening went 96 and 110 points too far. We suspect that on a busy PC the last places of the finger and its rest arrive together, so that iOS sees it lift while it moves. That is not proven, and nothing has been changed for it.
- No page of Apple that we know says that Zoom is what lets a touch screen in. An update of iOS can end it.
- With Zoom on, a double tap with three fingers on the iPhone enlarges the screen. Some people will do that by accident.
- Gestures with three or more fingers are not possible.
- While Full Keyboard Access is on, no key of the PC arrives, neither text nor the search. Measured on 23 December 2026 on an iPhone 14 Plus with iOS 26. After turning it off, typing worked again at once.
- Touches stay in the grid of the upright iPhone while the picture lies on its side. How MirrorHand reckons with that is decided in [0043](0043-landscape.md).
- As long as MirrorHand is connected as a keyboard, iOS shows none on the screen. The key «AL Keyboard Layout» of a remote control (`0x1AE`) is said to show and hide it, but we know no page of Apple about that. It lies within what `REPORT_MAP` has announced from the beginning, up to `0x3FF`, so nobody has to pair again. The step is `key keyboard`. Whether iOS obeys has not been tried yet.
- While an app sends only its video, MirrorHand touches nothing either (`VIDEO_ONLY`). It knows that from the shape of the picture and the model of the iPhone. The models with a Home button have the shape of a video, and an unknown model could have any shape: there a touch goes to a place that nobody sees.
- Other iPhones and other versions of iOS have not been tried.
