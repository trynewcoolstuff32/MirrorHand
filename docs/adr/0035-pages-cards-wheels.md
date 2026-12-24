# 35. Whole pages, closed apps, wheels, and no blind step

Status: proposed, 2026-12-23. Tested with a drawn iPhone only. What nobody has seen on a real one yet is listed under [Limits](#limits).

## Context

An AI had to do five things by hand, and often did them wrong:

- To read a page it needed a call for each screen, with half of the lines twice. It often stopped before the end without saying so.
- To close an app it opened the app switcher and swiped by a guessed point. Beside the right card lies another one, and there is no undo.
- To set a time or a date it swiped over the wheels by a guess and looked again, often ten times. Text recognition also leaves out a digit that stands alone, so the hour was missing in the list.
- After a tap that changed nothing, the next step of the same call still ran. A point or the enter key then pressed something on the page before.

## Decision

### Whole pages

`read all` reads from here to the end of the page in one call. It scrolls half a screen at a time, so that every line is seen twice, both times away from the bars. `mirrorhand/pages.py` puts the parts together:

- How far the page has moved, it takes from the texts and not from the finger. A page that rolls on too far does no harm as long as the two screens share a line.
- In the middle of what both screens show, it cuts between two lines. So a line comes once, even if it was read in two ways, and so does a bar that stays.
- If a paragraph is higher than the shared part, it is sewn together at the words that stand in both. If there are none, the answer has a «…» there.

The first line of the answer says where the text begins and ends and why: the end of the page, the time (`t=30`), 12,000 characters, or a page that has changed. If something is left, it ends with one step to copy. `read all back` scrolls up again and says whether the page stands where it began.

The step only scrolls. It presses nothing, and it never pulls a page down at its top, because that closes a sheet.

### Closed apps

`close Notes` closes this app, and `close` the one in front. Both open the app switcher and end on the home screen. A card has to pass three checks, because a wrong one closes another app:

1. Its name, above the card, is the whole name. «Chess» does not close «Chess Clock». A name at the left edge does not count, because its first word may be cut off. For `close`, the last card has to show words of the page that was in front.
2. The finger first lifts the card by 90 units and rests. Its name has to go along, and no other. Else the finger puts the card back.
3. After the swipe the name has to be gone. If it is still there, the finger tries once more. Then the answer is `NO_EFFECT`.

If no card has the name, nothing is closed, and the answer lists the names that were seen.

The person is not asked in general. Apps keep their state when they are closed, and opening them again undoes it. A question each time would only be clicked away. The person is asked if the page shows that something has begun: a button such as «Cancel», «Save», «End» or «Stop», or a recording or transfer that runs. For `close Notes` this is looked for on its card. It counts as the kind `delete`.

`close` without a name is a blind step. «Close the dialog», «close this tab» and the like are refused with `tap Close`, because a small model means the cross on the page.

### Wheels

`pick 7:30`, `pick 24 December 2026` and `pick Finland` turn the wheels of iOS until they show it. `mirrorhand/wheels.py` reads them and says which one has to turn how far:

- A wheel is recognised by its fading. In one row everything stands out in full, and above and below it less and less. So a list is no wheel, and nothing is touched there.
- A digit that text recognition has left out is set three times side by side and read again. That way it is read, because it looks like a word.
- The three rows in the middle correct each other. In 29, 80, 31 the middle one is 30.
- A wheel that goes on behind its end is turned the shorter way. If that does not work, it ends there and is turned the other way.

The finger rests before it lifts, so that the wheel does not roll on. Then the wheels are read again, and turned again if needed, for at most 30 s. The answer says what they show. A date is set in the order year, month, day, because iOS changes the day if a month is too short for it.

A text that is not in sight is searched for up to both ends of the wheel. If the rows are in the order of the alphabet, that goes in larger steps. If a wheel only has steps of 5 minutes, or if several wheels could be meant, nothing is turned, and the answer has the step that works.

The person is not asked. A wheel only chooses, as `set` does with a switch, and turning it back undoes it. What sends or saves the choice is a button, and for that the usual rules hold.

### No blind step

A call stops before a step if all three are true:

1. The last step that touched the iPhone should have changed something on the screen and has not. These steps should: `tap`, `hold`, `double`, `drag`, `swipe`, `flick`, `pinch`, `back`, `apps`, `scroll`, `paste` and `key`.
2. The screen still looks the same, also 1 s later. An effect that comes late counts.
3. The next step does not say what it has to find: `tap`, `hold`, `double` or `drag` with a point, `pinch` without a text, `swipe`, `flick`, `back`, and `key`.

These never stop a call:

- Keys that may leave no trace: `esc`, `tab`, the arrows, `cmd+c`, `cmd+s` and the like. They neither count as a step without effect nor as a blind one.
- A tap on a text field. It only shows a cursor.
- `type`, `clear`, `home`, `open`, `set` and `wait`. They check their own effect, or have none.
- A step between the two that has found its text, such as `expect Wi-Fi`. Then the AI has checked the page itself.

The answer is `NO_EFFECT` with the number of the step that did nothing. The rule holds within one call. In the next one the AI has seen the screen, so the same steps run.

## Consequences

- A tap that only sets a cursor in a field that MirrorHand does not recognise costs one more call.

## Limits

- `read all` has not run on a real iPhone. Open are lists that load more while they are being read, pages with a second area that scrolls by itself, and the time for each screen.
- It does not see what a page shows only after a tap, such as «more», and it does not scroll sideways.
- A bar higher than 14 percent of the screen can hide a line. That is likely in landscape.
- In a page of nothing but photos no text says how far it has moved. Then the way of the finger counts.
- `close` has not run on a real iPhone. Open is above all whether the name goes along with a lifted card, or fades. If it fades, `close` never closes anything and says so.
- Text on a card is small. A draft on an older card may be overlooked. On the page in front it is not.
- `close` works on an upright iPhone only.
- `pick` has not run on a real iPhone. Open are the distance of the rows, how strongly they fade, and whether a wheel stops where the finger lifts.
- `pick` does not know the wheel with days such as «Thu Dec 24» as a date. There the text has to be written as it stands: `pick "Thu Dec 24"`. The calendar with one field for each day is no wheel: `tap 24`.
- The rule about blind steps sees only what moves on the screen. A tap whose effect cannot be seen, such as «like» on a small heart, counts as one if at least 3 points side by side change.

## To try on a real iPhone

None of these commands saves, sends or deletes anything. The first word in brackets is where to start.

| Command | It is right if |
| --- | --- |
| [home] `open Settings; read all` | the answer ends with the last row of the page and has no line twice |
| [Settings] `scroll up 9; read all back` | the page stands at its top again, and the answer says so |
| [home] `open Notes; home; close Notes` | the answer is «Notes» is closed, and the app switcher has no card of it |
| [Settings] `close` | the same for Settings |
| [home] `close Chess` without such an app | nothing is closed, and the answer has the names of the cards |
| [Clock, a new alarm] `pick 7:45`, then `pick 23:05` | the wheels show it. End with `tap Cancel` |
| [Clock, Timers] `pick 0:15:00` | the same. Do not start it |
| [Settings] `tap 355 10; tap 250 300` | the second tap is left out with `NO_EFFECT`, because the first one changed nothing |
