# Sessions, replays and bug reports

MirrorHand notes every step an AI takes on your iPhone. From these notes it makes a replay, a draft for a bug report, comparisons, and an overview of tokens and delays. The code is in `mirrorhand/journal.py` and `mirrorhand/report.py`.

Nothing is sent anywhere. All files lie in the folder `.mirrorhand` of your user profile.

**Not yet tried with an iPhone.** Tested so far: invented pages, real files, real programs that get killed while they write, and Microsoft Edge without a window. The comparison of screens also ran on 16 pairs of real screenshots. [What only a device can tell](#what-only-a-device-can-tell) lists the open points.

## What is kept, and for how long

| File | Content |
| --- | --- |
| `sessions/2026-12-22_14-03-21/steps.jsonl` | one line for each step: time, who, what, answer or error, place of the finger, duration, tokens, delays |
| `sessions/2026-12-22_14-03-21/0001.webp` | each different screen once, up to 750 pixels wide, 50 to 200 kB |
| `sessions/2026-12-22_14-03-21/replay.html` | the replay, once somebody has asked for it |
| `reports/2026-12-22_14-10-05/` | a bug report: `report.md`, `screen.png`, on request `steps.gif` |

- A new session begins after 30 minutes without a step, after 500 steps, and with every start of a program. Two programs, such as Claude and Codex, write two sessions.
- Sessions older than 7 days are deleted. If all of them together take more than 500 MB, the oldest go first. This happens only while MirrorHand runs.
- To keep a session, rename its folder: leave the time, add a space and a name, for example `2026-12-22_14-03-21 before the update`. Use letters, digits, spaces, dots, hyphens and underscores.
- To delete everything, delete the folders `sessions` and `reports`. Windows refuses this for a session that is still being recorded. It is free after 30 minutes without a step, or once the program has ended.
- Reports stay until you delete them, because you may have worked on the text.

### What is private

- The pictures show your iPhone the way the AI got to see it. What MirrorHand has blacked out for the AI is black here too.
- Typed text is stored as its length: `type (15 characters)`. It is also replaced where it shows up later, for example on the screen or in an error message, whole or in parts of at least three words.
- This has gaps. The pictures still show what was typed. A word that the text recognition misreads stays. A text of fewer than 4 characters is only replaced in the step that typed it.
- The files are not encrypted. Every program that runs under your name can read them.

### Settings

The studio has a switch for both on the page Approvals & Privacy. They stand in `settings.json` in the folder `.mirrorhand`. A change counts from the next step on.

```json
{"journal": {"on": true, "typed": false}}
```

- `on`: anything but `true` ends the recording. Without this setting, MirrorHand records. Earlier sessions stay for the rest of their 7 days.
- `typed`: with `true`, typed text is stored in clear too. The replay then shows it, a bug report still leaves it out.

## Watch a session again

Open the page History in the studio: it lists the sessions and plays each one again with its pictures. Tokens and delays are on the page Usage & Speed. A program gets the same replay from `GET /v1/sessions/<id>/replay` of the [local API](API.md#sessions), or from Python:

```python
from mirrorhand import journal, report

journal.sessions()                             # the newest first: id, title, started, seconds, who, steps, failed, tokens
session = journal.read("2026-12-22_14-03-21")  # without a name: the session with the latest step
report.replay(session)                         # the path of the page
```

The page is a single HTML file that needs no network and loads nothing. It needs a browser from May 2024 or later. It was tested in Edge.

| Key | Effect |
| --- | --- |
| Right or Down, Left or Up | next picture, previous picture |
| Home, End | first, last |
| Space | play, pause |

`replay.html#12` opens at step 12. The page is German if the browser is, otherwise English, and follows its light or dark colours. The bars show how long each step took or how many tokens it cost. A failed step is red and has an exclamation mark.

The page holds all pictures of the session: 4 MB for 60 steps and 33 MB for 499, with pictures of 50 kB each. It shows everything the journal has, so it is for you alone. To show a problem to others, make a bug report.

## Compare two versions of an app

Run the same steps with each version, both times from the same starting point:

```python
j.begin("Shop 1.2")                            # the steps that follow belong to a new session with this title
j.begin("Shop 1.3")                            # after the update, before the same steps
j.flush()

after, before = (journal.read(s["id"]) for s in journal.sessions()[:2])
report.compare_runs(before, after).text        # for an AI or a terminal
report.replay(after, before)                   # a page with both runs side by side and the differences numbered
```

```text
2026-12-22_14-03-21 «Shop 1.2» against 2026-12-22_14-20-44 «Shop 1.3»: slower: 1, new errors: 1, looks different: 6
5 open Shop: Slower: 1.2 s → 2.9 s
5 open Shop: «Pay 6.20» is now «Buy 6.20».
7 type (23 characters): The same differences as in step 6.
9 tap Pay: Fails now: NOT_FOUND Pay
```

- Two steps belong together if they do the same with the same thing and come in the same order. Numbers, places and the value after a colon may differ: `Wi-Fi: Home` and `Wi-Fi: Off` are the same row. A step that only one run has is reported as missing or added.
- «Slower» means at least 1.5 times as long and more than 300 ms.
- Other content on the page is a difference too, such as news or another account.

## Compare two screens

```python
found = report.compare(before, after)          # two screens from phone.screen() or session.screen(number)
found.text                                     # one line for each difference
found.changes                                  # the same with boxes, in units of 1/500 of the width
found.picture()                                # both screens side by side with numbered boxes
```

| Kind | Example |
| --- | --- |
| `text` | Wi-Fi: «Home» is now «Off». |
| `switch` | Bluetooth: now off. For a tab: Search: now selected. |
| `new`, `gone` | New: «Personal Hotspot». |
| `moved` | 4 texts, from «Bluetooth» on, moved down by 70. |
| `look` | Looks different: near «Pay». This can be a colour, an icon or a picture. |
| `page` | Another page: «Settings» before, «Wi-Fi» now. |

The status bar, the home indicator, a scroll bar, a blinking text cursor and the noise of the video do not count. A film, an advertisement or an animation does. If fewer than 30 % of the texts are on both screens, the result is «another page», also after a long scroll.

## Report a bug

In VS Code, the command «Report a Bug» does it, for other programs `POST /v1/report` of the [local API](API.md#everything-else). From Python:

```python
j.flush()                                      # wait until the last step is on the disk
r = report.bug(screen=phone.screen(), video=True, language="en")
r.folder, r.title, r.text, r.files
```

This writes a folder with a draft for a GitHub issue. Without `screen`, it takes the last screen of the session.

- `report.md` has the title, the error message on the screen, the steps to reproduce, the same steps for MirrorHand, the device and the last 15 steps.
- `screen.png` is the screen. `steps.gif` shows up to 13 pictures of the steps with the finger in them.
- The title is yours, or the first line on the screen that sounds like an error in English, German, French, Italian or Spanish. If there is none, it names the failed step or the page.
- The steps begin where an app was opened. Failed attempts in between are left out.

**Before you publish it:** look at the pictures and read the texts. Both come from your iPhone. The first paragraph of the draft lists what it contains and reminds you of this. The name of the iPhone and typed text are left out. In the steps for MirrorHand, put a text of your own where it says `(15 characters)`.

Texts from the iPhone stand in the draft as code. GitHub makes no link, no mention of a person and no HTML out of them.

## Tokens and delays

`report.overview(session)` says it in words, `report.totals(session)` in numbers.

```text
2026-12-22_14-20-44 «Shop 1.3»: 10 steps in 4.1 s, 1 failed, about 2076 tokens (estimated)
Median: finger touched after 64 ms, first change after 195 ms, still after 710 ms

step        count  failed    median   tokens
tap             3       1    520 ms       96
look            1       0      6 ms      640
```

- Tokens are an estimate: one for 3 characters, one for 28 × 28 pixels of a picture. Only the maker of the AI knows the real number.
- Delays count from the start of the step until the finger touched, until the picture changed, and until it held still.

## For programs that record

```python
j = journal.Journal(about=lambda: {"model": "iPhone14,8", "ios": "26.1", "points": [428, 926], "app": "Shop 1.3"})
j.step(outcome, "Claude", before, after, tokens=85, delays={"touch": 64, "change": 180, "still": 380})
j.step(Outcome(step), "Claude", before, after, error=e)     # a step that failed
j.problem                                                   # why the last step is not stored completely, otherwise empty
```

- `step` returns at once and never raises. Nobody may draw into a picture after handing it over.
- `about` is called when a session begins, and must return at once. All its values are optional. A bug report uses `model`, `ios`, `points`, `pixels` and `app`.
- Call `flush` before `read` and `bug`. Otherwise the latest steps may be missing.
- When a program ends, its journal waits up to 3 s for the disk.

`steps.jsonl` has one JSON object per line. A line that a crash has cut off is skipped when reading.

| Line | Fields |
| --- | --- |
| the first | `format` (1), `started`, `title`, `version`, `about` |
| a screen | `screen` (its number and the name of its picture), `height`, `picture`, `elements`: kind, x, y, width, height, text, state |
| a step | `t`, `who`, `name`, `step`, `typed`, `what`, `more`, `at`, `answer`, `ms`, `tokens`, `delays`, `error`, `before`, `after`, `lost` |

`before` and `after` are numbers of screens. `lost` is how many steps before this one could not be noted. Empty fields are left out.

## If something is missing

| What you see | Why |
| --- | --- |
| «No picture» in a replay | the disk was too slow, full, or the picture is damaged. Texts and steps come first |
| «3 steps before this one are missing» | the disk stood still for a long time, or the folder could not be written |
| `NO_SESSION` | nothing has been recorded, recording is off, or the session was deleted |
| `NOT_WRITTEN` | the disk is full, or the page is open in a program that locks it |
| a typed word in the texts | the text recognition misread its neighbours. Black it out before you publish |

## What it costs

Measured on a laptop with 8 processor threads that was busy with other work.

- A step waits 0.03 to 0.07 ms for the journal (median of 120 steps with two pictures of an iPhone each). The longest wait was 1.5 ms, and 27 ms while other programs used all processor threads.
- Storing a picture takes 25 to 170 ms in the background, depending on its size and the load of the PC.
- Waiting pictures take up to 130 MB of memory. From the seventh waiting step on, the journal gives up pictures.
- A comparison of two screens takes 0.1 to 0.3 s. A page that compares two runs of 60 steps takes 3 to 8 s.

## What only a device can tell

- Whether the delays agree with what a camera sees.
- Whether pictures of the video compare as calmly as screenshots, above all during fast movements.
- Landscape, and iPhones with a home button or another height of the status bar. The upper 5 % and the lower 2.5 % of the screen do not count at the moment.
- How often the list of error words finds the message, and how often it takes an ordinary sentence for one.
