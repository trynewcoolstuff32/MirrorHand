# 18. Notifications over ANCS, known iPhones in one file

Status: proposed, 2026-12-22. Not yet tried on a device: no test used Bluetooth.

## Context

The iPhone's notifications should appear in the Windows notification centre, and MirrorHand should know more than one iPhone.

iOS gives notifications to paired Bluetooth devices through the [Apple Notification Center Service](https://developer.apple.com/library/archive/documentation/CoreBluetooth/Reference/AppleNotificationCenterServiceSpecification/Introduction/Introduction.html) (ANCS). The PC is already paired as a keyboard. Windows has noted ANCS among the services of the iPhone we test with.

Notifications contain one-time codes and private messages, and MirrorHand lets AIs use the iPhone.

## Decision

Notifications, `mirrorhand/notices.py`:

- The PC reads ANCS over the connection that the iPhone has opened to the keyboard. It never calls an iPhone that is not connected.
- Off by default. The key `notices` in `settings.json` switches it on; it is read once per second.
- What was on the iPhone before the connection is not shown. iOS marks these notifications.
- Texts stay in memory. The log contains neither texts nor names of apps. Which apps may report something: [decision 36](0036-notifications-chosen-and-pressed.md).
- `Notice` is complete, for the person. `Notice.for_ai()` is for every AI. It has no text at all if a code, a password or a sign-in link could be in it. Taking out only the code would mean to know for sure which word it is.
- The id of a notice has a random part for each connection, because the iPhone gives the same numbers again. An old button cannot press a new notification.
- All Bluetooth calls are in one place, see [decision 40](0040-one-connection-for-music-battery-and-calls.md). In the tests, a stand-in that speaks ANCS takes the place of the iPhone.

Known iPhones, `mirrorhand/devices.py`:

- `devices.json` holds the name, model, keyboard layout and last connection of each iPhone, and which one is active.
- An iPhone has one identifier over Bluetooth and another one over AirPlay. Windows calls every iPhone «iPhone», and pairing again gives it a new identifier. So `in_use()` puts together what can only be one: the iPhone in the picture, and the only one over Bluetooth that has never shown its screen, was there within the last minute and does not name another model. If the one in the picture is known already, only a pairing counts that is younger than its last connection. Otherwise a new entry is made. Without a picture nothing is put together.
- The model comes over AirPlay, and over Bluetooth from the Device Information Service (0x180A), read once for each connection. If the two do not match, a wrong pair is taken apart again.
- An iPhone that is paired again never comes back under its old Bluetooth identifier, so the entry keeps the last eight. If one of them does come back, the new one was another iPhone: it gets an entry of its own, and the old one its place. After several changes nobody can tell which one was wrong. Then both are strangers again, and MirrorHand asks the person to turn off Bluetooth on one of them for a minute.
- These identifiers stay in the file. The API gets a random id instead.
- Whatever is seen is touched. The iPhone whose picture begins becomes the active one, unless the person has chosen another one since then, and only the active one gets reports (`_decide()` in `mirrorhand/service.py`). The answer depends on times and not on what was asked before, so it stays right if the file cannot be used for a while. If another iPhone is connected instead, nobody gets anything, and MirrorHand says why.
- An iPhone that only connects does not take over, unless it was paired after the active one was here for the last time: most likely it is the same one.
- If the person chooses another iPhone than the one in the picture, the mirroring ends, so that the chosen one can show its screen.
- When another iPhone comes into use, every gesture and text that is under way ends with an error, from an AI and from the person alike, and nothing stays pressed on the old one. That includes what was only waiting for its turn. Only then does the new one get anything. An AI has to look at it first, see [decision 11](0011-one-gate-for-every-hand.md).
- «Connected» means what Windows says about the connection itself. Its list of subscribers still names an iPhone that has left, and reports to it then wait for up to a minute.
- Windows may also call a connection alive that is over, for example after this PC has slept. So MirrorHand asks the iPhone itself, for something that Windows cannot answer: when a report has waited for 2 s, and when its own clock shows a gap of more than 5 s. Without an answer the iPhone counts as out of reach, what is on its way ends with `NO_BLUETOOTH`, and the Bluetooth services start again so that it can connect anew. They also start again, once, if no iPhone is back 8 s after such a gap.
- There is no such question in quiet times. It could disturb the session of the notifications, and at the first touch it comes in any case.
- Windows sometimes leaves a question unanswered for 40 s and answers the same one at once if it is asked again. So the question for the device is asked up to three times, 2 s apart, and again in the next round.

## Consequences

- Whoever passes a notice on has to know the reader: `for_ai()` for everyone except the window in front of the person.
- What is left in `for_ai()` was written by strangers. An AI must get it as information, not as an instruction.
- The module shows nothing itself. The app does, and it has to escape the texts, because Windows takes notifications as XML.
- Windows keeps what its notification centre shows in a file (`wpndatabase.db`). A text that the app shows there is on the disk.
- `act()` can accept a call or delete a message. No AI may use it, see [decision 36](0036-notifications-chosen-and-pressed.md).
- `in_use()` gets the sender of a picture only after it has been let in. Each new identifier makes an entry, and strangers in the network can invent any number of them.
- An AI misses some harmless texts too, for example those with the word «code» or with six digits in a row.

## Limits

- Two iPhones that are paired, both connected, and have never shown a screen: the first picture does not tell which one it is. If they are of the same model, MirrorHand asks the person to turn off Bluetooth on the other one for a minute.
- If the Bluetooth of an iPhone is off while a freshly paired second one of the same model, whose screen was never shown, is connected, MirrorHand takes the two for one. **What is meant for the first one then goes to the second one**, until the first one connects over Bluetooth again. If it was paired again in the meantime, only removing the entry in the list of devices puts it right. The model helps only if the iPhone tells it over Bluetooth, which happens a moment after it has connected.
- A new picture is noticed after up to half a second. A touch in that time still goes to the iPhone before, if both are connected.
- Not known: whether Windows lets a program use ANCS while MirrorHand is the keyboard. `python -m mirrorhand.notices --check` tries it once and says at which step it stops.
- The iPhone asks for a permission: Settings > Bluetooth > (i) next to the PC > Share System Notifications.
- Phone Link from Microsoft uses the same service. Both at once are not tested. When MirrorHand stops listening, it tells the iPhone so, which may end it for the other program too. The same goes for `--check` while MirrorHand listens.
- Windows may report changed services only because MirrorHand has just opened them. After two short sessions in a row, such reports no longer count in the first 5 s. Whether they occur is not known; `--check` counts them.
- What arrives while the iPhone is not connected is not shown later.
- Not tried with an iPhone: a connection that is dead, and a PC that wakes up. By calculation, a dead one is noticed about 7 s after the first touch, and after a sleep within about 5 s. How long the iPhone then takes to come back is not known.
- An AI can still see a code if it does not have six digits and no known word is next to it. The words for code and password are known in more than 40 languages.
- ANCS has no pictures and no replies. Of each text, the PC asks for at most 1000 bytes.
- ANCS gives the local time without a time zone. If the PC has another one, the time is wrong.
- The corners of the iPhone 17e and 18 are assumed, those of the iPhone Duo are not known.
