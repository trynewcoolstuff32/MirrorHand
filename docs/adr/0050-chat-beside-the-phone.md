# 50. The chat stands beside the phone

Status: accepted, 2026-12-26. Tried with drawn states and on a desktop that nobody sees, not yet with a real iPhone and a real AI.

## Context

The conversation with Claude or Codex ([ADR 0028](0028-chat.md)) could only be had on the small card above the clock. Somebody who watches the AI work on the iPhone wants to see the conversation next to the phone and write there.

The drawer ([ADR 0047](0047-drawer-beside-the-phone.md)) is already beside the phone. It is short and narrow, hangs at half height, shows the questions that must not be missed, and its window never takes the keyboard.

## Decision

The chat is a column of its own, not a page of the drawer. It needs the whole height of the phone, a text field with the keyboard and a conversation that stays.

- A button with a speech bubble in the bar and Ctrl+K open and close it. Ctrl+K therefore no longer reaches the iPhone. Whether it is open is kept in `window.json`.
- The column is a glass window of its own, owned by the phone window. Unlike the other parts it can be activated.
- It stands beside the phone with room for the glow of the orange frame ([ADR 0049](0049-orange-frame-while-an-ai-works.md)). The drawer hangs on the other side if it has room there, otherwise the column stands beyond it.
- The phone keeps its size. If the column has no room on the right, the phone steps to the left and goes back when the chat closes. The place that is stored is the one before the step. It makes room again when it gets another size or shape: by the buttons, by a pulled corner, by a turn of the iPhone or for a video.
- Where the monitor has no room for both, the column lies over the phone. It goes away while a question is open, so that the question can be read.
- While the column or its field has the keyboard, no key goes to the iPhone. Esc in the field and a click on the picture give it back.
- The keyboard never goes to the iPhone by itself. If the column goes away under somebody who writes, for a question, keys are ignored until a click on the picture, Esc in the field or closing the column.
- The card and the column show one state: the same messages, the same draft, the same choice of program. The backend is unchanged.

## Consequences

The window grows and shrinks to the side. There are two text fields of Windows for one draft, and what is typed in one is written into the other.

## Limits

- Only the last 20 messages are there, as many as the service keeps. They are plain text without formatting, and they cannot be selected or copied.
- Tab does not move between the field and the buttons of the column, and the buttons have no keyboard focus.
- At a start with the chat open the keyboard is on the iPhone.
- How the focus moves between the real windows and the field is not covered by an automatic test, because tests run on a desktop that nobody sees. It has to be tried by hand.
