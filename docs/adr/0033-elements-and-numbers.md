# 33. What is on the screen, and numbers that stay

Status: proposed, 2026-12-23. Tried on pictures of one iPhone (iOS 26, most of them dark) and on drawn pages, not yet in long use on a device.

## Context

`look` gave an AI every line of text with its place, such as `t 242,291 Text`. It did not say whether a switch is on, which icons there are, or which texts belong to one row. Whatever was missing cost a picture.

An AI reads its whole history in every step. So a line is not paid for once but again and again.

## Decision

Finding, `mirrorhand/elements.py`:

- No trained model and no new package. The picture is split into cells of 4 x 4 points, and a cell counts if an edge runs through it. The words from text recognition are taken out first. Cells that touch form an icon, a photo, the outline of a button or a line between two rows.
- Symbols get names such as `back` or `share`, see `mirrorhand/symbols.py`. They are compared with 260 drawings of our own, made of lines and arcs. A name counts only if it fits well and clearly better than every other one. If in doubt, the icon has no name.
- `back` matters most. In iOS 26 it is a disc of glass at the top left, and whatever the page has scrolled under it shines through. If the arrow has no name yet, it is looked for again in this corner by its colour alone, pure white or pure black.
- Nothing that was read gets lost in silence. Words that stand in no element at the end become one.
- What is left out needs evidence on the picture:
  - The page behind a dialog, if nothing on it is as bright as on a page in use, and the dialog has four closed edges.
  - The keys of a keyboard, if they stand in even rows and one row has at least nine of them. The keyboard is one element.
  - What has slid under a bar at the upper or lower edge, where iOS 26 blurs it. A word counts as blurred if its largest steps from one point to the next stay below a third of its contrast, while the other words of the page are sharp.
  - A line that the bar of Safari or the lower edge cuts off. Half a line would look like an entry of its own.
- An AI learns that something is left out. `find` returns notes next to the elements: `dialog in front; the page behind is left out`, and `more below` if something is blurred or cut off at the lower edge. Without evidence there is no note, so silence does not mean that a page has come to its end.
- Text recognition overlooks single digits. They go on a small sheet, each three times side by side like a word, and are read again. Without such a doubt nothing is read twice.

Remembering, `mirrorhand/memory.py`:

- A number belongs to one thing on one page for the whole session. It never moves on to another thing. If the thing is gone or says something else, `NUMBER_GONE` comes instead of a tap in the wrong place.
- A row is recognised by its first text, everything else in the row goes with it. The place alone is not enough: after a row was deleted, the next one stands there with the same buttons.
- An AI gets the whole page once, then only what is new, gone or changed. A page that it has seen before is recognised: `Settings again: 1-14`. Notes come once for each page, and again after scrolling.
- After 30,000 characters of other text the whole page comes again, because the AI may no longer have it.
- An icon can get a name with `name 12 Cart`. MirrorHand keeps a picture of 24 x 24 points of it in `icons.json` on this PC and recognises the icon in later sessions.

## Consequences

- Judged on 33 pictures of one iPhone against lists written by hand, 622 elements: 597 right, 23 with a wrong text, name or kind, 2 missed, 8 invented. The rules were tuned on most of these pictures. On pictures that had not been used before, about 82 of 100 elements were right.
- The first look at a page takes 35 % fewer characters than one line per text with its place did, although icons, buttons and switches are in it now. Four looks in a row take 66 % fewer. A page that is known already takes about 25 characters.
- Finding takes 50 ms on average and 109 ms at most for a picture of 666 x 1440 points, on a PC that was busy with other tests. While it was idle, an earlier version took 26 and 44 ms. The second look adds 13 ms on average, it is needed on about half of the pictures.
- The pictures were seen again brighter, compressed or moved by 3 points. Of about 1,800 numbers that were kept, none moved on to another thing.
- A new symbol is one more drawing in `symbols.py`, a string with lines and arcs. Nothing of Apple is shipped.

## Limits

- The light design, iOS 18 and iPhones with other widths have been tried on drawn pages only, except for one light page in Safari.
- What text recognition misreads stays misread. On a restless photo it leaves out names of apps. The icon is found all the same, without a name.
- A symbol that only one app uses has no name. Pale symbols on a photo are missed at times, and so are symbols in strongly compressed pictures.
- Only the back button is looked for again when the page shines through its glass. On drawn pages, other round buttons over a photo or bright colours were often missed.
- A dot in a ring at the end of a row is an icon without a name or a state.
- Of the bars that float over a page only the one of Safari is known, by the address in it.
- `more below` does not come on every page that goes on: in the last count on 10 of 13, and on none of 18 others.
- A menu that opens after a long press dims the page behind it only a little. What is behind it is listed too, and touching that closes the menu.
