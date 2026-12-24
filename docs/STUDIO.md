# Studio

The studio is the interface of MirrorHand for everything that needs more room than the iPhone window. It is a page of the [local API](API.md) and opens in a window of its own. This guide is for people and AI agents who add pages to it. Why it is built this way: [decision 24](adr/0024-studio.md).

To open it from source, run `.\start.cmd studio`. A program sends `POST /v1/studio`, for example with `{"page": "devices"}`.

## Look at it while you work

```
python tests/studio_double.py
```

This starts the studio with an invented iPhone and prints an address that opens once. Every line that you enter prints a new one. A line with JSON changes the state before, for example `{"state": "ai", "who": "Claude", "step": "open", "what": "Safari"}`. The files are read anew with each reload, so there is nothing to build. Only a new file needs a restart.

## Add a page

A page is one file in `mirrorhand/studio/pages/`:

```js
// SPDX-License-Identifier: FSL-1.1-MIT
/** Turns the sound of the iPhone on and off. */

import { group, row, toggle } from "../controls.js";
import { call } from "../server.js";
import { say } from "../words.js";

export default {
  id: "example",
  icon: "sound",
  colour: "pink",
  find: ["example.sound"],

  async show({ body, signal }) {
    const settings = await call("GET /v1/settings", null, signal);
    body.append(group({ title: say("example.group") },
      row({ id: "example.sound" }, toggle({ value: settings.sound, onchange: (sound) => call("PUT /v1/settings", { sound }) }))));
  },
};
```

Then:

1. Import it in `pages.js` and put it into one of the groups of `GROUPS`. That is its place in the sidebar.
2. Add its words to `words.js`: the id of the page, and a key for each row.

   ```js
   example: ["Example", "Beispiel"],
   "example.group": ["Sound", "Ton"],
   "example.sound": ["Play Sound", "Ton abspielen", "audio music"],
   "example.sound.note": ["On this PC.", "Auf diesem PC."],
   ```

3. Add its address to `STATES` in `tests/test_studio_page.py`, or in `tests/test_studio_flows.py` for automations and sessions, with an entry for each state in which it looks different, for example `"example": ({}, {"state": "offline"})`. An entry changes attributes of `Studio` in `tests/studio_double.py` or the state of the iPhone, and `press` names a control to press before. The tests then look at the page in both languages, light and dark, at up to five widths.
4. Write a test for each thing the page can do. At the end, 95 % of its lines must have run.

The tests build exactly this page, so the example works.

### What a page is

| Field | Meaning |
| --- | --- |
| `id` | its address `#/<id>`, and the key of its name in `words.js` |
| `icon`, `colour` | a name from `symbols.js`, and `blue`, `green`, `orange`, `red`, `purple`, `pink`, `teal`, `indigo`, `dark` or `grey` |
| `find` | keys of the rows, groups and charts that the search should find. It looks through title, remark and the third text in `words.js`, and leads to the one with this id |
| `needs` | a request such as `GET /v1/skills`. If this MirrorHand comes without it, no way leads to the page: not in the sidebar, not in the search |
| `show(page)` | fills the page. The old page stays until it has finished, and after 200 ms a sign for waiting appears |

`show` gets an object with:

| Field | Meaning |
| --- | --- |
| `body` | the element to fill. The title is there already |
| `signal` | an `AbortSignal` that ends when the person leaves the page. Pass it on to every request |
| `watch(listener)` | calls `listener(live, before)` now and with every change of the state, until the person leaves. `live.status` is what `GET /v1/status` says |
| `rest` | what follows the id in the address. `#/devices/a1` leads to the page `devices` with `rest` as `a1` |
| `query` | what follows `?` in the address, as `URLSearchParams` |
| `name(words)` | changes the title, for a page with `rest` |

If `show` fails with an error of the API, the shell says so and offers another try. With `NOT_AVAILABLE` it says that this MirrorHand comes without that part.

## Talk to MirrorHand

From `server.js`:

| Function | Meaning |
| --- | --- |
| `call("PUT /v1/settings", { sound: false }, signal)` | the answer, or a `Failure` with `code` and `detail` |
| `maybe("GET /v1/sessions", signal)` | the same for reading, but `null` if this MirrorHand comes without that part |
| `film(canvas, signal, width, fps)` | draws the live picture on a canvas until the signal ends |
| `address("/v1/sessions/…/replay")` | where an `<iframe>` finds a page of the API. Give it `sandbox: "allow-scripts"` and nothing more |
| `missing` | ids of the pages that nobody can see, so that no link leads there |

Everything a page needs has to be a request in [docs/API.md](API.md), so that other programs can do it as well.

## Words

All texts are in `words.js`, in English and German. Labels and buttons in English use title case, sentences do not. German uses «du» and the ß, which becomes ss in Switzerland.

| Function | Meaning |
| --- | --- |
| `say("steps", 3)` | «3 steps». `{0}` and `{1}` stand for values. With a bar in the text, the first half is for exactly one |
| `either({ en, de })` | the right one of two texts that come from MirrorHand |
| `doing(status)` | what the AI does right now, for example «opens Safari» |
| `actor("Skill wifi-off")` | who used the iPhone, in words for people: «Automation “wifi-off”», «Website Test», «You» or the name of the AI |
| `explain("CODE detail")` | `[words, detail]` with the text from `words.js` for this code. If there is none, `words` is everything |
| `facts("Claude", when(…), failed && …)` | «Claude · Today, 18:08 · 1 error». What is missing is left out, and a line ends only between two of them |
| `number(1234.5, 1)`, `percent(0.3)`, `moment(64)`, `duration(74)`, `when(1798000000)`, `day(…)`, `clock(…)` | as usual in the region of the person. `moment` takes ms, `duration` takes s, and the others take s since 1970 |

An error code of the API can be a key as well. Then `complain` says that text instead of the code.

## Controls

All of them are functions in `controls.js` that return an element. They work with mouse, keyboard, finger and screen reader, and in light and dark. A page needs no CSS for them.

### Lists

| Control | What it is |
| --- | --- |
| `group({ title, note, id }, ...rows)` | a card with rows, a title above and a remark below. Without rows it is `null` |
| `row({ id }, ...controls)` | a line of a card. `id` is a key of `words.js` and gives the title, the remark (`<id>.note`) and the place for the search |
| `row({ title, note, icon, colour, value, href, onclick, wide }, ...controls)` | the same with everything named. With `href` or `onclick` the whole line can be pressed. With `wide` the controls get a line of their own |
| `fold({ title, value, id, open }, ...rows)` | a card that shows its rows only when somebody opens it |
| `hero({ icon, colour, title, note, id }, ...more)` | a large sign with a title at the top of a page |
| `empty({ icon, colour, title, note, action })` | what a page shows when there is nothing to show |
| `tile(icon, colour)` | the coloured square alone |

A control inside of a row takes its name from the row. Outside of a row it needs a `label`.

### Values

| Control | What it is |
| --- | --- |
| `toggle({ value, onchange })` | on or off |
| `segmented({ value, options, onchange })` | one of 2 to 4 short choices. `options`: `[[value, words], …]` |
| `tiles({ value, options, onchange })` | the same with pictures. `options`: `[[value, words, remark, picture], …]` |
| `select({ value, options, onchange })` | one of many |
| `stepper({ value, min, max, step, words, onchange })` | a number. `words(value)` says it with its unit |
| `slider({ value, min, max, step, words, onchange })` | a value by feeling |
| `shortcut({ value, onchange })` | a combination of keys such as `Ctrl+Shift+H` |
| `chips({ value, options, onchange })` | several of a few, such as the days of the week. `options`: `[[value, words, name], …]`, with `name` for a screen reader |
| `field({ value, hint, type })` | a line of text, a `password` or a `time`. Read its `value` when a button is pressed |

`onchange` may return a promise. If it fails, the control goes back to its old value and a toast says why. So the page never shows a setting that MirrorHand has not taken.

### Actions

| Control | What it is |
| --- | --- |
| `button(words, onclick, { kind, icon, large })` | `kind` is `primary`, `plain` or `danger`. While `onclick` runs, the button takes no second press and shows that something happens. Behind an open sheet it only waits |
| `sheet({ title, note, content, buttons })` | a window in front of the page. `buttons(close)` returns its buttons, and the promise gives what `close(value)` got, or `null` after Escape. Enter in a field presses the blue one |
| `confirm({ title, note, yes })` | asks before something that cannot be undone. The promise gives `true` or `false` |
| `toast(words, { icon, bad, detail })` | a short message that goes away by itself |
| `complain(error)` | the same for an error. Buttons and values do that by themselves |
| `progress({ label, value })`, `spinner()` | for work that takes longer. `value` goes from 0 to 1, or is missing if nobody knows |
| `grip({ label, onmove })` | at the end of an `li`: moves it within its list, by mouse, finger or arrow keys. `onmove(from, to)` puts it there for good |

### Charts

`chart({ id, title, note, items, series, ends })` in `charts.js` is a card with columns for things that follow each other, such as the steps of a session.

- `items`: `[{ name, values }, …]`, one column each. The values rise: 66, 176 and 380 ms are three parts of one column. What nobody measured is missing or `null`.
- `series`: `[{ name, words }, …]`, one for each value. `words(value)` says it with its unit.
- `ends`: what stands below the first and the last column.

Above the columns stands the median. Whoever points at a column with the mouse, a finger or the arrow keys gets its numbers there. The chart is `null` if there is nothing to show. A list below should hold the same numbers, for people who do not see the chart.

### Steps of an automation

An automation is a [skill](SKILLS.md). `steps.js` takes its file apart and puts it together again. `open(text)` gives `{ before, steps, after }` with the `line` of each step, `close(file)` the text, and `describe(line)` says a line in words: `{ icon, colour, title, note }`. A line that it does not understand keeps its text. Only MirrorHand decides whether a file can run, so a page sends it and shows the answer.

### Everything else

`el("div.card", { onclick }, ...children)` in `dom.js` builds everything else, and `add(node, ...children)` puts children into an element that is there already. Both leave out children that are `null`, `true` or `false`. There is no way to put HTML into a page: names, app contents and errors come from outside and always stay text. A page sets no `style` attribute either, because the Content Security Policy forbids it: `el(kind, { style: { "--width": 3 } })` sets a property that the CSS uses.

## Rules for pages

- One thing at a time, and the most important thing first. A remark only where the title is not enough.
- No «Save» button: a change counts at once. The editor of automations is the exception, because half a change would not run.
- Ask with `confirm` only before something that cannot be undone.
- A row or a button stays the same element while its words change. Otherwise a press gets lost.
- What a finger should hit is at least 44 px high and wide. Text has a contrast of at least 4.5 to 1.
- Sizes and colours come from the properties at the top of `style.css`. What only one page needs is in `pages.css`.
