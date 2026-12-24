# 48. One page until the picture is there

Status: accepted, 2026-12-24. Tried with drawn states, not yet with a person who has never seen MirrorHand.

## Context

Without a picture, the window showed three steps, the code, a line for Bluetooth and a line for the Wi-Fi, each with its own state and advice. Somebody whose Bluetooth was connected read «connected» and wondered why there was no picture. The buttons to minimize and close the window came only when the mouse was at the upper edge.

The second picture in [docs/desktop](../desktop/README.md) shows one page: a drawing of what to tap, one sentence, and what is going on.

## Decision

- The page is as large as the phone and says the one thing to do now. It speaks only of the picture. Whether the mouse shall work too is a question for later: the [drawer](0047-drawer-beside-the-phone.md) asks it once the picture is there.
- The drawing shows the upper right corner of an iPhone with its Control Center, and the button for Screen Mirroring in it. MirrorHand draws it itself; nothing in it comes from Apple.
- If the service can start the mirroring from the PC, there is a blue button for that instead of the sentence for the iPhone. If it was in vain, the page gives the reason and the sentence for the iPhone, and the button tries again.
- The iPhone asks for the code before it connects, see [decision 5](0005-no-bonjour-own-pin.md). So the page cannot wait for the question:
  - Until the first iPhone has been let in, the code stands below the sentence.
  - An iPhone that was let in before does not ask, so it sees no code. If there is no picture after 15 s, the code appears all the same, because it may be another iPhone. A hint about the Wi-Fi comes with it.
  - When UxPlay says that somebody asks for the code, it takes the place of the drawing.
- `Local\MirrorHandFrames` says which of the three it is, in 4 bytes at 172: 0 for nobody, 1 for the first iPhone, 2 for one that asks now. UxPlay keeps a list of those it has let in, and the service only looks whether it is empty.
- The three buttons of every window are always on the page, at the upper right. The bar above the phone would have them a second time, so it stays away. A right click opens the menu.
- Tab and the arrows go through all buttons, Enter and Space press them. Without a choice, Enter presses the blue one.

## Consequences

- Who has paired the iPhone before but has Bluetooth turned off hears nothing about it here. Without Bluetooth, the service cannot start the mirroring, and the page shows the sentence for the iPhone.
- The wheel turns for a minute, 9 pictures per second, and again when the page changes or somebody opens the window anew. Then it goes and the words stay: a wheel that stands still looks broken, and one that turns costs 8 % of a core, measured over 10 s with the release build. A page at rest costs 0.2 %.

## Limits

- A second iPhone waits up to 15 s for its code. It is always in the answer of `mirrorhand status`.
- «Help» opens a page in the browser.
- The mini window shows only the logo, or the code.
- Screen readers hear nothing, as in the [main window](0046-main-window.md).
