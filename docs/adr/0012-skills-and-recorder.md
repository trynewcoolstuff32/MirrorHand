# 12. Skills: one file for people, agents and MirrorHand, recorded by doing

Status: proposed, 2026-12-23. Tested with two simulated phones and the text recognition of Windows, not on a device.

## Context

An AI agent that finds its way through an app needs a look and a decision for every page, each time again. Most tasks on a phone are the same every time.

Recordings of points break as soon as a message arrives, a list is scrolled differently or an app is updated. Recordings can also contain passwords, and a flow can come from a stranger.

## Decision

- **One file.** A skill is a folder with a `SKILL.md`, as Claude and Codex use it. People and agents read it, MirrorHand runs the one block in it that is marked `act`. Its inputs are described in the text and not in the head of the file, because the checker for Claude skills refuses unknown keys there.
- **Texts, not points.** A step names what stands on the screen. What else was there during the recording follows as a remark: the place, a text beside it, a picture, what came next. A person can read, change or delete all of this, and the step still runs.
- **Values come last.** The steps are taken apart before the inputs are filled in. So a value can contain quotes, semicolons or whole steps and is still only a text.
- **No guessing, no repeating.** [docs/SKILLS.md](../SKILLS.md#run-one) lists the order in which a target is searched. If two fit equally well or the next page does not appear, the run stops and says where. It never does a step twice, because a second tap could send or pay twice. Only a switch is touched again, as long as it shows the old state. If the step may already have been done when the run stopped, the message says so.
- **Back to where the recording began.** An app opens where it was left. The same button can stand on another page: with `tap "Message"` in the chat with somebody else, the text would go to them. So after `open` the run goes back until the recorded page is there. The recorder leaves out its own way back, and takes the title of the app as the sign.
- **Whose text is it?** A text field may still hold the text of the last run, and typing would double it. The recorder notes that a field was empty. The run then replaces an old search and its own text, and stops for any other. It types first and deletes afterwards: `clear` marks everything, and without a cursor in the field that could be a list of mails.
- **Never scroll up with the finger.** At the top of a sheet the same movement closes it. So the search goes down to the end, taps the clock, which takes a list back to its beginning, and goes down once more.
- **Look whether it has worked.** A switch is touched only if it stands wrong, and has to stand right afterwards. If iOS has corrected a typed word, the run stops, because the next step might send it.
- **Nothing done is a failure.** A step with a `?` is left out if its target is not there. If that was so for all of them, the page or its language is a wrong one, and an agent that hears «done» would believe it.
- **A pause means patience.** During a recording, nobody can tell whether the page was slow or the person was reading. So the run gives this page twice the time, up to 60 s, and goes on as soon as the recorded text is there.
- **A second look before the touch.** A dialog or a banner can cover the target between the recognition and the touch. So the run compares this part of the screen with the newest picture first. After scrolling it also waits until the list has stood still for 0.3 s, because at its end a list springs back by about a row.
- **Repairs are offered.** The report contains the line that would fit better. The file changes only when a person agrees.
- **Proven before it is saved.** A recording shows what a person did, not that it works without them. So it is a draft, and `save()` only takes the skill that the report of a second run hands out. Nobody can take back what was sent, bought or deleted. So this run ends before such a step, and `run()` refuses a draft if nobody says which steps these are. Rules about names and places can miss a button. So the recorder adds what it has seen: if the typed text was gone from its field on the same page, it went out.
- **The recorder tests every line.** It runs the search of the later run on the recorded screen, and writes the shortest line that leads back to what was touched. If a text is there twice, it adds the text beside it.
- **Nothing out of sight.** A file is refused if it can show a reader less than MirrorHand would run: with invisible characters, with steps far to the right, or with HTML above them, because a comment is missing on a rendered page.
- **A question is not a part of the flow.** iOS asks for a permission once. So the answer is optional, and bound to the text of the question if it stands close to the button: the same button under another question gets no touch.
- **A long way of the wheel is one movement.** The window leads it with two fingers that take turns at the edge of the glass. The recorder adds them up. Only fingers that move at the same time are a zoom.
- **In doubt, a text is secret.** It is only saved if the screen shows it afterwards and no word for password, PIN or code stands at its field. Of a number pad and the keyboard of the iPhone, not even the places are saved.
- **A run is also a test.** `check` compares texts as texts and only the rest as a picture, because a misread letter would otherwise look like a changed page.

- **Two languages in one line.** `tap "Today"  # or "Heute"` works on both iPhones. Two files for each skill would drift apart, and two optional steps would hide that a button is missing.
- **Skills that come along are read only.** They stand last in the search, so an own skill or one of the project wins. A change is saved as an own skill. Only for these files MirrorHand passes on what the head says about reading, writing and checking: a file from a stranger could claim anything.
- **Sending depends on what the guard sees.** It knows the arrow of a message by the plus beside the text. So `messages-reply` and `whatsapp-reply` look for the arrow beside this plus, and `mail-reply` for a line with the subject. Without these signs nobody would be asked, and the skill stops.
- **Saving is left to the person.** The guard has no question for it. So a skill for an event, a reminder, an alarm or a city ends with the page filled in.

## Consequences

- A run needs no network and no tokens. An agent writes one step, and looks at the iPhone only when a run stops.
- The program that records must pass on the screen as it was when the finger came down. With an older one, the skill would contain a wrong text.
- What an agent does during a recording becomes part of it. What a person touches on the iPhone itself does not.
- Before a run gives up on a target, it can scroll 40 times.
- An AI that starts a skill sees a masked screen. So do its runs, and a target such as a phone number is not found there. With the real screen, a skill could tell an AI digit by digit what it may not see.

## Limits

- Measured with random flows on the simulated phone, each one recorded and repeated:
  - On a fresh iPhone, 428 flows: none stopped, and 20 ended as intended before a step that sends.
  - On an iPhone with changed pages, 289 flows: 1 stopped at a symbol that it had found in the wrong place.
  - On the same iPhone once more, 285 flows: 3 stopped at a password field that still showed dots, and 10 because an app was left at another tab.
  - In none of these 1002 flows did the report say «done» with another page open or a switch standing wrong. Typed texts were not compared.
  - Three changes came later: the wait after scrolling, the strict `beside`, and the bar at the bottom.
- Not checked on a device, gestures: how far a list glides, from which speed and duration on a touch counts as a flick or a long press, how fast a held backspace deletes.
- Not checked on a device, pages: where the home screen has its apps, whether a tap beside the clock reaches the list under an open Dynamic Island, the words of the permission questions in five languages.
- With a recorded skill, the iPhone must have the same language and a similar width.
- An app that was left at another tab has no way back. Only a touch on the tab, as a step of the skill, leads to the right one.
- Turning with two fingers, the volume and lock buttons are not recorded. Date wheels and maps do not always end at the same place.
- A text field without a magnifier looks like a text. If a person touches it again after typing an input into it, the skill cannot name it, and the run stops there.
