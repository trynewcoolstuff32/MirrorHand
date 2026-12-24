# 43. Landscape: which way the iPhone lies, and turning an app

Status: accepted, 2026-12-24. The places after «Left» are measured on an iPhone 14 Plus. The search for the side and the step `rotate` have run on a drawn iPhone only.

## Context

The touch screen of MirrorHand keeps the grid of the upright iPhone, however the picture lies. Measured at six places on 23 December 2026, after «Rotate Screen > Left» of AssistiveTouch, with everything from 0 to 1:

- Left: x of the finger is y of the picture, y of the finger is 1 minus x of the picture.
- Right: x of the finger should be 1 minus y of the picture, y of the finger x of the picture. That follows from half a turn. Nobody has measured it.

The picture is the same on both sides, so it does not say which rule holds. With the wrong one a finger lands on the opposite point of the screen and presses something else. Until now MirrorHand therefore touched nothing in landscape.

## Decision

### Finding the side

Before a step with a finger, MirrorHand finds out the side if it does not know it. Only the dot of AssistiveTouch proves it, because it follows a finger on every page:

1. The finger goes down on the dot, moves down by 60 units and rests there for half a second. Then it goes half the way back and rests again.
2. If the dot has gone along both times, that proves the side. The finger holds the dot, takes it back to its place and lifts there.
3. If not, the finger may have a button under it, at the opposite point of the screen. So it lifts where it is, 60 units above the place where it began. No button is pressed from there, and no sheet closes, because the finger has gone up.
4. Then the other side has its turn. If the first finger has taken the page along, MirrorHand rolls it back.
5. If nothing proves the side, the step fails with `LANDSCAPE`. Nothing has been pressed.

A finger does not go down at all if a switch, a field, a symbol or a large button is known to be at the opposite point, or if there is no room below the dot.

A step that aims at a point fails with `CHANGED` if the page stands elsewhere afterwards. One that aims at a text looks for it again.

### How long the side counts

Whoever turns the iPhone from one side to the other changes much of the picture, if only on the way. So the side counts only as long as all of this is true:

- Nothing large has changed since, except while MirrorHand was watching the effect of its own touch.
- The picture has not been upright since.
- No picture has changed while nobody looked for more than 0.5 s.
- The person has not taken over.
- It was found out less than 120 s ago.

This is asked before each step and again right before each touch. In between, a step may have waited for its target or for the answer of the person. Then the step fails with `CHANGED`, and the AI has to look again. Before a step, MirrorHand finds the side out anew. The side that was right the last time is the first guess.

### Turning an app

`rotate left`, `rotate right` and `rotate upright` go through the menu of AssistiveTouch: the dot, Device, Rotate Screen, and the side. Right beside «Rotate Screen» is «Lock Screen», which would end the picture. So MirrorHand never touches a remembered place:

- The dot is known by its rings, and only near an edge.
- A name of the menu counts only letter for letter, in German or English, if it is there once and other names of the same menu are around it.
- After each touch MirrorHand looks again. If a name is missing, it closes the menu and says which one.

After turning, the dot shows whether the picture lies as wanted. If it cannot show that, the side counts that was chosen in the menu, unless the picture was on its side before.

`rotate` says so if the app stays upright. It does not turn AssistiveTouch on or off, because that is a setting of the person.

### Considered and rejected

- **Remember only the side that MirrorHand has chosen itself.** That does not help if the person holds the iPhone sideways, and it is wrong as soon as they turn it.
- **Tap a harmless place and watch.** No place is harmless in every app, and most of them show nothing.
- **Take the page along instead of the dot.** This was the first version. It worked without AssistiveTouch. But something else that changed at the same time looked like a page that followed, and the finger lifted on a button. The drawn iPhone had not shown that, because its buttons were never pressed by a finger that had moved. Now they are, as on a real one, if it lifts less than 82 units beside them.
- **Move the page, let go, and move it back.** At its top a sheet would close, and a page that fits the screen shows nothing once the finger has gone.

## Consequences

- An AI can use apps in landscape. Things are smaller there: 428 instead of 926 points share the height, and MirrorHand reckons with that when it looks for symbols.
- `scroll to` does not get back to the top by itself, because there is no bar with the time to tap. It says `scroll up 9` instead.
- While AssistiveTouch is on, the search, shortcuts and capital letters do not arrive. The answer of `rotate` says so.

## Limits

- Not measured: «Right», any other iPhone than the 14 Plus, an iPad, and upside down.
- A finger in a game, on a drawing or on a wheel leaves a trace. Known texts and buttons it avoids, these it cannot see.
- Without AssistiveTouch, or with its dot in the lowest quarter of the screen, MirrorHand touches nothing in landscape.
- On a page where a large film plays all the time, no side counts for long, so many touches fail with `CHANGED`.
- If somebody turns the iPhone from one side to the other within the second in which MirrorHand watches the effect of its own touch, it takes that for the effect.
- The dot has been compared with two real pictures. Over a busy page, faded to 40 percent, it can be missed. Then `rotate` says that it is not there.
- We do not know whether a sheet can be pulled down in landscape. Then `scroll up` at its top could close it.
