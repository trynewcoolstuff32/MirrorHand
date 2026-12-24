# 36. Notifications: the person chooses the apps, presses the buttons and opens the app

Status: proposed, 2026-12-23. Tested with a stand-in that speaks ANCS. Not yet tried on an iPhone.

## Context

[Decision 18](0018-notifications-and-devices.md) brings every notification of the iPhone to the PC, or none. On a Mac the person can turn them off for each app.

Apple gives no list of the apps on the iPhone. A Bluetooth device learns of an app only through its notifications.

A notification has up to two buttons that work from outside, a positive one such as «Answer» and a negative one such as «Decline» or «Clear». `notices.py` could press them, but nothing called it. Such a button may accept a call or delete a mail.

A click on a notification showed the window of MirrorHand and no more. On a Mac it opens the app.

## Decision

Which apps:

- MirrorHand remembers each app that has shown a notification while it was listening: its bundle id, its name, and whether the person wants to hear of it. New apps are on.
- What an app says that is switched off goes nowhere. `notices.py` drops it before anybody is told, so the window, the studio and the API do not need a filter of their own. Its buttons cannot be pressed either.
- Switching an app off also takes away what it has shown so far, a call too: everybody hears that it is gone, and its buttons no longer work. On the iPhone nothing changes.
- The list is in `notice_apps.json` and not in `settings.json`. That file has a fixed table of names, and these ids come from the iPhone.
- Only the service writes the file. The API passes a change on over the control port. So there is one writer and no lock, and a change counts from the next notification on.
- If the file is only busy, MirrorHand reads no notifications until it can be read. Taken for empty, it would be replaced, and an app that is switched off would come through.
- At most 300 apps. When one too many comes, the oldest that is switched on goes. A choice of the person is never forgotten.

Buttons:

- Only the person presses them, never an AI, not even with an approval. Calls are the exception, see [decision 40](0040-one-connection-for-music-battery-and-calls.md). The way is the command `notice_press` at the control port, which refuses everybody but the person, as with the answer to a question ([decision 11](0011-one-gate-for-every-hand.md)).
- The local API has no request for it. An AI program can call that one too, and MirrorHand could not tell the difference. The window speaks to the control port directly.
- Only a button with a label can be pressed: without one, the person has not seen what it does.
- If the iPhone does not answer within 20 s, MirrorHand gives up and takes the order back. A call must not be answered long after the person has stopped waiting.

Click:

- `POST /v1/open` opens the app with the step `open`, the same that an AI uses: the icon on the home screen, or the search of the iPhone. It gets the name that the iPhone gave for the notification, so it is in the right language.
- The step `open` takes a name such as «Booking.com» for a website. Here it is always an app: an option of the step says so, which nobody can write in the step language.
- The wish counts as one of the person, as with files. An AI at work makes way.
- Without a picture, the mirroring starts first, if MirrorHand knows the way ([decision 34](0034-connect-again-by-itself.md)). Otherwise nothing is touched.

Codes:

- If a one-time code is in a notification, the event has it a second time, in the field `code`, only the digits. So the window can offer to copy it with one click.
- `mirrorhand/codes.py` looks for a word such as «code» near the digits, in English, German, French and Italian. In case of doubt it finds nothing.
- The field is for the person only. What an AI gets stays as strict as before: whatever has a code comes without any text, and without this field.

Silence:

- While a Focus is on, the iPhone marks new notifications as silent, and the window shows none of these. That is what the person has chosen there, so nothing changes here.
- But they may wonder why nothing comes. So `GET /v1/notices/apps` says how many of the last ones came silently, and what is wrong if none can come.
- After a new pairing, the iPhone may take the subscription and never send anything. Usually it begins with the notifications that are there already. `--check` names this silence as a finding of its own.

## Consequences

- The names of apps that have sent something are on the disk now, without any time and without what they said. The log still has neither.
- An app has to report something once before the person can switch it off.
- The event `notice` carries the labels as `positive` and `negative`. The window can show them as they are, in the language of the iPhone.

## Limits

- A program under the same Windows account that calls itself `human` can press a button. The control port keeps honest programs in order, it does not stop malware.
- The click opens the app, not the message: ANCS does not say where that is.
- Two apps with the same name cannot be told apart, because the search of the iPhone does not show the bundle id.
- Apple gives other devices no more than these two buttons, and no reply with a text.
- One list for all iPhones. Who switches off an app on one has it switched off on the other.
- The texts of an app that is switched off still come to the PC, into the memory. They end there.
- That a Focus makes every notification silent was reported to us, not measured. The iPhone does not say that one is on, and a single app can be silent too. So `silent` is a hint and no proof.
- A code without a word next to it is not found, and in other languages only with a word that looks alike.
- The list has no button that empties it. Without `notice_apps.json`, MirrorHand starts a new one after its next start.
