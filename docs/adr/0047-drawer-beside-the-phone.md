# 47. A drawer beside the phone

Status: accepted, 2026-12-24

## Context

The window drew a black case around the picture, and a Dynamic Island on top of it that said what the PC was doing. A real iPhone draws its own island into the picture, so there were two. The drawn one covered the status bar, and nobody could tell which of the two belonged to the iPhone. Everything else, from the screenshot to the settings, was in a menu behind three dots.

The pictures in [docs/desktop](../desktop/README.md) show the picture without a case, and a drawer at its right side.

## Decision

- The window shows the picture of the iPhone and nothing around it: round corners, a fine bright line and a shadow.
- The drawer hangs at the phone without a gap, at half its height. Closed, only a handle is there. A click brings it out as far as the last time. A hand that pulls the handle gets symbols first and then their names.
- It holds a screenshot, copying a text, files, skills and the settings. Above them stand what the iPhone plays and how full its battery is. If a value is not known, its line is not there. The title opens the menu with everything else.
- What the island said, the drawer says: what an AI does, what is on its way, what is missing. It comes out for that by itself and goes in again.
- A question stands alone in it, with its whole text, also without a picture of the iPhone. For a message to one person that is who gets it and what it says. If the text is longer than the room, «yes» cannot be pressed before the person has scrolled to its end. The keyboard begins with «no».
- It never lies on the picture. If the right side has no room for a question, it hangs on the left. A phone on its side, or a narrow monitor, may have too little room on both. There the phone gets smaller or rests a little further to one side.
- The bar above the phone lies directly on its edge. It has the symbol that opens the main window, Home, and the App Switcher at the left, and the three buttons of every window at the right.
- The bar comes when the mouse goes to the upper edge, or after a tap there. A finger on the picture does not bring it any more.
- F9 opens the drawer for the keyboard. Arrows and Tab go through its buttons, Enter and Space press them, Esc closes it.
- The offer to set up mouse and keyboard comes once, when the first picture is there and nobody has used them yet.

## Consequences

- Nothing drawn by MirrorHand looks like a part of the iPhone.
- A phone on its side can be as wide as the monitor without about 370 px.
- While the bar is there, a swipe for the Control Center begins on the picture. Right above it, the bar takes the hand.
- The drawer is a window of its own with the blurred desktop, like the bar. Both are placed behind the phone, so they come out from behind it.

## Limits

- The mini window has no drawer. It does not show that an AI works; the card above the clock does.
- While the phone changes its size, the drawer is gone, and it comes out again after that.
- A swipe from the edge that begins beside the picture cannot begin where the handle is, 47 px at half the height.
