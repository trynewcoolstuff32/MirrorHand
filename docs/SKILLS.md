# Skills

A skill is a flow on the iPhone that has a name, for example `low-power`. The studio calls skills Automations. You record it once or write it by hand. After that MirrorHand runs it without an AI model, so it needs no internet and no tokens. An AI agent starts it with one step: `skill low-power`.

Tested with two simulated phones and the text recognition of Windows. Not yet tested on an iPhone.

## Record one

1. Start the recording in MirrorHand, or with `POST /v1/record/start` of the local API. MirrorHand goes to the home screen first, so that the skill can start from any page.
2. Open the app. If it has tabs at the bottom, touch the one you need, even if it is already open: the next time, the app may begin at another one.
3. Do once what the skill should do, with mouse and keyboard in the mirrored picture. MirrorHand cannot record what you touch on the iPhone itself.
4. Stop the recording and type a name.
5. MirrorHand does it once more, without you. The skill is only saved if this second run goes well. It ends before a step that sends, buys or deletes something, because you have just done that for real. Everything else happens twice: a note that you have written during the recording is there two times.

You can take your time. The skill does not repeat your pauses. It goes on as soon as the next page is there, and is more patient where you have waited.

The skill says what you have touched, not where. A touch on the row Wi-Fi becomes `tap "Wi-Fi"`, an app becomes `open "Settings"`, and scrolling down to a row becomes `scroll to "About"`. A switch becomes `set "Low Power Mode" on`, so it does not matter how it stood before. If something has no text, the skill keeps a small picture of it.

iOS asks for a permission only once. So your answer becomes `tap? "Allow"`, a step that is left out if there is no such button. If the text of the question stands close to the button, at most a quarter of the screen's width away, the skill notes it too, and does not give the same answer to another question. MirrorHand recognises these questions in English, German, French, Italian and Spanish.

A comment in the file says what was left out:

- a tap after which nothing changed, unless it was on the active tab
- the way back to the first page, if the app was still at another one. The skill finds this way itself
- a tap on the wrong row, if you went back within 4 s
- two fingers, unless they zoom, the volume and lock buttons, and keys that no step can press

**Passwords and codes are not saved.** A text you type is only saved if two things hold: the screen shows it afterwards, or a part of it if it is long, and the page does not ask for a password, a PIN or a code. Otherwise the skill has an input such as `{password}` and needs it at every run. Taps on a number pad or on the keyboard of the iPhone are not saved either. There the skill waits until you have entered the code yourself.

**Everything else is saved as it is:** what you typed, the names you touched, one or two texts of the pages that came up, and small pictures of icons. Read the file before you give it to someone.

To type another text at every run, replace the text in the file by an input, for example `type {title}`. Replace it in every line that has it.

## The file

Your skills are in `%USERPROFILE%\.mirrorhand\skills`, those of a project in its folder `.mirrorhand\skills`. If both have the same name, the one of the project counts. Each skill is a folder with a `SKILL.md`:

~~~markdown
---
name: new-note
description: Write a note on the iPhone. Use it when something should be written down there.
---

# New note

- `{title}`: first line of the note
- `{text}`: everything else

```act
open Notes
tap "New Note"  # was at 440,81; then "Done"
type {title}
key enter
type {text}
tap Done
```
~~~

This is the format that Claude and Codex use for their skills, so they can read it too.

- **Steps:** one per line in the block marked `act`, in the same language as the tool `act`. The step `help` lists all of them. MirrorHand runs nothing outside of this block.
- **Only if it is there:** `tap? "Not now"` is left out if there is no such text. `hold?`, `double?` and `set?` work in the same way.
- **One of several:** `expect "Sent" "Try again"` waits until one of these texts is there, and the report says which one.
- **Inputs:** `{title}` is an input. The line that starts with ``- `{title}`:`` says what it is for. An input is always a text. If it contains `; tap Delete`, MirrorHand types that and does not tap anything. A line break in it is refused. `{{title}}` stands for the characters `{title}`.
- **Any text:** `*` in a text to look for stands for anything, as in `tap "* new messages"`.
- **Other skills:** `skill new-note title=Shopping text="Milk; bread"` runs another skill.
- **Name:** `a` to `z`, `0` to `9` and single hyphens, at most 64 characters. The folder has the same name.

What stands behind a `#` helps to find the target and to notice a wrong page. The recorder writes it. You can change it or leave it out. Several remarks are separated by `;`.

| Remark | Meaning |
| --- | --- |
| `or "Wecker" or "Alarms"` | Other names of the target, in another language or version of the app. They stand first in the remark, and the first name that is there counts. |
| `was at 90,420` | Where the target was. It decides between equal texts. At this place, a similar text counts too. A place in the bar at the bottom means this bar, whatever its height. |
| `field at 90,420` | The same for a text field, whose text may be another one the next time. |
| `empty field at 90,420` | The same for a text field in which nothing stood but its hint. |
| `beside "Kim"` | Several targets have this text. The one in the row of «Kim», or right below it, is meant. |
| `beside "Kim" at 62,255` | A point moves along with this text. |
| `looks like icon-1a2b3c.png` | A picture of the target, in the folder of the skill. |
| `then "My Networks" or "Office"` | After the step, one of these texts is on the screen. |
| `then "Sent" within 30 s` | The same, if the next page can take more than 8 s. |
| `sends what was typed` | During the recording, the text left its field with this step. So the second run ends before it, even if MirrorHand does not know the button. |

Places are in units: the screen is 500 wide, the origin is at the top left. Any other remark is for people.

## Run one

An AI agent uses the step `skill new-note title=Shopping text="Milk; bread"`. In VS Code, you use the command «Run Skill». Programs use `POST /v1/skills/new-note/run`. If an input is missing or unknown, MirrorHand says so before the first step.

For each target, MirrorHand does this:

1. It waits until the text is on the screen, for up to 8 s. Capital letters, accents, spaces and letters that look alike, such as `l`, `1` and `I`, do not count.
2. If the text is missing, it takes a similar one at the old place: another number, as in «3 new messages», or a misread letter. A number from an input is never replaced by another one. Otherwise it looks for the picture of the target on the whole screen.
3. It scrolls down, up to 20 times. Then it taps the clock, which takes a list back to its beginning, and scrolls down once more.
4. It takes a similar text at another place, but only if there is exactly one. The text named after `beside` has to be there in any case: «Delete» in the row of somebody else is never touched.

**An app opens where it was left.** After `open`, the skill goes back until a text named after `then` is there, and if that does not help, until it finds the next target. It goes back 5 pages at most. A page without a button for that may be a sheet: after the search, the skill pulls it down.

**A text field may still hold what was typed last.** If it was empty during the recording, the skill replaces an old search, and its own text from an earlier run. Anything else may be your draft. Then it stops and leaves it alone.

After the step it waits up to 8 s for a text named after `then`. If none of them comes, it goes on only if the page has changed and the next target is on it. After `set` it looks whether the switch has turned. After `type` it stops if another text stands there, for example because iOS has corrected a word.

If iOS asks a question just before the skill touches the page, the question gets the touch. The skill notices this: at the recording, the next page was behind the question, and now it is still the old one. Then it stops.

**It stops instead of guessing.** The message says where, and how to go on:

```
low-power stopped at step 3 of 5, tap "Next": AMBIGUOUS «Next» is there twice, at 90,420 and 90,480
To go on, run it with the same inputs and start_at=3, or start_at=4 if you do this step yourself.
```

So an AI agent can do this one step and let the skill do the rest: `skill wifi-off start_at=4`. If this step may already have been done, for example because only the next page is missing, the message says so: a second touch could send or pay twice. MirrorHand never taps twice for one step, with one exception: a switch that still shows the old state. It never answers a dialog that the skill does not name.

If all steps were left out because none of their targets is there, the run has failed: `NOTHING_DONE`. The page is probably another one, or in another language.

If a target has moved, the skill finds it and offers the new line for the file. The file only changes when you agree.

## Let it run by itself

MirrorHand can start a skill at a time of day, or every 1 to 1440 minutes, on all days or on some of them. You set this in the studio, a program does it with `POST /v1/schedule`.

- **MirrorHand has to run, and the iPhone has to be mirrored.** There is no Windows service behind it, and MirrorHand does not wake up the PC. Not tested on a device: how long an iPhone stays mirrored if nobody touches it.
- **Nobody may be using the iPhone.** If you or an AI are busy with it, the run can still begin within 5 minutes. After that it is missed.
- **What was missed is not made up.** The history says why: `MISSED`, with the reason. It keeps 200 lines, and the same result several times in a row is one line.
- **One after the other.** Two skills never run at once. If the first one takes longer than 5 minutes, the second one is missed.
- **It asks as always.** Before a step that sends, buys or deletes something, the run waits 45 s for your answer. Without one it ends.
- **After a crash it does not run again.** Nobody knows whether the message has already gone out.
- **When the clocks change,** a time that is left out in spring counts as one hour later. Of a time that comes twice in autumn, the first one counts.

The inputs are kept as readable text in the file `schedule.json`. So a skill that needs a password or a code cannot be planned.

## Skills that come with MirrorHand

There are 27 of them, in `mirrorhand/starter`. `help skills` lists them, as does the window. **None of them has been tried on an iPhone yet.** The head of each file says whether it only reads or also writes, and when it was checked on which iPhone.

| Skill | What it does | Ends before |
| --- | --- | --- |
| `weather-today`, `calendar-today`, `reminders-today`, `fitness-today` | read what the app shows for today | |
| `morning-briefing` | reads weather, events and mails | |
| `mail-inbox`, `mail-from`, `messages-recent`, `whatsapp-recent`, `calls-missed` | read a list and open nothing in it | |
| `travel-time` | reads distance and time by car from Apple Maps | |
| `linkedin-digest`, `tiktok-inbox`, `tiktok-feed`, `strava-feed` | read what is new there | |
| `mail-reply`, `messages-reply`, `whatsapp-reply` | write a text and send it | asks you before it is sent |
| `calls-back` | calls somebody from the list of missed calls | asks you before it calls |
| `calendar-new`, `reminders-new`, `alarm-new`, `weather-add-city` | fill in a page | saving, which is left to you |
| `instagram-story` | opens the gallery for a story | choosing and publishing |
| `new-note`, `timer-start`, `spotify-play` | do it at once | |

- **The iPhone can be in German or in English.** The steps carry both names of a button. The files say which names nobody has seen on an iPhone yet.
- **Days and times are left to you,** because the wheels for them have no names that a step could touch.
- **A skill of your own with the same name comes first.** If you change one of these, MirrorHand saves it with your own skills, and the original comes back when you delete it. It no longer counts as checked.
- They are based on [mirroir-skills](../THIRD_PARTY.md#skills) and stay under the Apache License 2.0.

## Use it as a test

For your own app, a skill can check that nothing has changed by accident. `phone` is anything with the three functions of `Phone` in [`mirrorhand/model.py`](../mirrorhand/model.py).

```python
from mirrorhand import skills

report = skills.run(skills.load("checkout"), phone, {"item": "Milk"})
skills.keep(report, "reference/checkout")  # once, when everything looks right

report = skills.run(skills.load("checkout"), phone, {"item": "Milk"})  # after every change of your app
for difference in skills.check(report, skills.kept("reference/checkout")):
    print(difference)
```

It prints one sentence for each difference, such as `step 4, tap "Basket": «Total: 12.00» is now «Total: 0.00»`. It compares texts, switches and pictures, but not the clock and the battery. The reference holds a picture of every page, so keep it out of public repositories.

## Skills from other people

A skill can do everything on your iPhone that you can do by touch. Read the block marked `act` before you run one, and the skills that it calls. A project that you download can bring skills along, and they count before your own ones of the same name.

MirrorHand refuses a file that hides a step from its reader: with invisible characters, below HTML, or to the right of column 120. It also refuses links that lead out of the folder, and skills that call each other in circles. A file has at most 100 kB, a run at most 200 steps.

## Limits

- A skill holds the texts of one language. On an iPhone in another language it stops at the first text.
- An AI agent sees placeholders such as `[mail 1]` instead of phone numbers and e-mail addresses. A skill that looks for one of them does not find it when an agent starts it. Take another text of the same row.
- What is gone after the recording, such as a note that you have deleted, is not there for the second run. Such a skill has to be written by hand.
- `only a place, there is nothing to recognise it by` marks a step that touches a point without a check. Replace it by a text if there is one.
- Pictures of icons fit iPhones whose screens are about as wide as yours.
- Wheels for a date or a time, maps and drawings are recorded as movements. They do not always end at the same place. For a wheel, write `pick 7:30` there instead.
- Another number in a text counts as the same thing only for counts, such as «3 new messages». «Invoice 7» is not «Invoice 8».
