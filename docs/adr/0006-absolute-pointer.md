# 6. Absolute pointer

Status: Replaced by [0009](0009-touch-screen-and-keyboard.md), 2026-12-23. It was never measured with MirrorHand on a device.

## Context

Decision 4 spends most of its time on finding the pointer. [phoneuse-windows](https://github.com/Azulitoquintero/phoneuse-windows) and [iphone-use](https://github.com/xhoantran/iphone-use) (both MIT) describe a second mouse with absolute coordinates and report that iOS puts the pointer exactly there.

They contradict each other on the click. phoneuse, measured on iOS 26: only the buttons of the absolute mouse count. iphone-use: iOS ignores them, the click must come from the relative mouse.

## Decision

- `hid_peripheral.py --pointer` adds report 5 to the Bluetooth description: three buttons, X and Y from 0 to 32767. Without the option, the description stays byte for byte as published before.
- Presses follow phoneuse. A tap sets the pointer, waits 0.1 s for a short way and 0.2 s for a long one, presses and releases.
- To be measured before it becomes the default: a tap, a long press and a swipe on a device, with the effect checked on the screen.

## Consequences

- No search, no acceleration, no guess on dark buttons.
- Nobody has to pair again after an update.
- With the option, an iPhone may keep the old description until the user forgets the PC and pairs again. An iPhone 14 Plus on iOS 26 subscribed to the new mouse without that. A subscription does not prove that a click works.
- `click` and `down` fail with a message if no spot was set before. According to phoneuse, the relative button would do nothing.

## Limits

- If iphone-use is right, a tap does nothing and still reports success.
- According to phoneuse, an absolute move with the button held ends the touch after about 90 ms. Dragging needs relative moves, and those depend on the pointer speed that `calib` measures.
- Another project reports that every press ends after about 0.12 s if AssistiveTouch has «Perform Touch Gestures» on. Long presses and swipes would then become taps.
- Landscape is not tested.
