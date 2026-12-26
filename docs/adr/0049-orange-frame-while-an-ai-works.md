# 49. An orange frame while an AI works

Status: accepted, 2026-12-26. Tried with drawn states, not yet on the desktop with a real iPhone.

## Context

An AI and the person share one iPhone. The drawer and the card say who has it, but the drawer is closed most of the time. Somebody who looks over at the phone should see at once that an AI is at work.

## Decision

- While the state is `ai` or `approval`, a narrow orange line lies around the screen, with a wider soft glow that reaches outwards. It follows the round corners.
- The orange is warm (`#D97757`, `AI_AT_WORK` in `theme.rs`), like the rim that Claude shows while it uses a computer or a browser.
- The glow breathes slowly, once in 2 s. The line holds still.
- The glow stands still if Windows shows no animations (`SPI_GETCLIENTAREAANIMATION`), if the PC has at most 4 logical processors or if it is used remotely. The window looks at this when it starts and when Windows reports a change.
- Without a frame, or with a still glow, the breath draws nothing anew.
- It stays while the AI asks the person, because the AI still has the iPhone. So it does not blink away and back.
- It is not there while the person has paused the AI, when nothing happens or when the iPhone is away.
- It fades in and out in 0.45 s.
- The window draws it on the surface of the shadow. That surface lies behind all others and lets every click through. So the frame covers nothing and catches nothing.
- The setting `ai_frame` turns it off. It is on unless the person says otherwise, and a change counts at once.

## Consequences

- The person can tell the state from across the room without opening anything.
- While the frame fades, the shadow is drawn anew with each picture of the monitor.
- While the glow breathes, the shadow is drawn anew 20 times a second.

## Limits

- What the breath costs in processor time was not measured.
- The limit of 4 processors is a guess. It was not tried on a weak PC.
- Where the bar or the drawer is out, the frame goes behind it.
- The switch is on the settings page of the window. The studio has none yet.
- A touch of the person ends the state `ai` only when the service reports it.
