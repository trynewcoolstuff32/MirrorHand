# 40. One Bluetooth connection for notifications, music, battery and calls

Status: proposed, 2026-12-24. Tested with a stand-in that speaks the services. On an iPhone, only the subscriptions were tried so far.

## Context

`notices.py` had its own connection to the iPhone, with its own way back after a disconnection. The iPhone offers more over Bluetooth to a paired PC: its battery (0x180F) and what it plays, over the [Apple Media Service](https://developer.apple.com/library/archive/documentation/CoreBluetooth/Reference/AppleMediaService_Reference/) (AMS). On our iPhone, while mouse and keyboard were in use, the subscription to AMS succeeded, and five reports followed.

## Decision

One connection, `mirrorhand/gatt.py`:

- `Line` holds the connection to the iPhone in use, and on it the services that the person wants. A service is a class that says of what it is made and gets what the iPhone sends.
- If the iPhone refuses one service, the others go on. That one is tried again on the same connection, with growing pauses. If none works, the connection is made anew.
- If the iPhone reports changed services, everything is opened again. Whoever opens a service late may cause such a report. So during the 5 s after that, it does not end the connection. When they are over, MirrorHand asks the iPhone whether the subscriptions still stand. If one does not, everything is opened again.
- One service after the other is opened, and one command after the other is written. Other projects saw that an iPhone drops commands that come together.
- A service that hangs holds up the next one for 2 s at most. The notifications may hang for longer, while the iPhone asks the person whether this PC may have them.
- It stays the connection that the iPhone has made to the keyboard. An iPhone that is not connected is never called.

Music, `mirrorhand/media.py`:

- It is on from the start: it only reads what the iPhone offers to every paired PC, and nothing leaves this one. `media` in the settings turns it off, together with the battery. In the studio, the switch is called «Music and Battery».
- The iPhone cuts long titles and says so. The rest is asked for one value after the other. If the next track has begun meanwhile, the answer is dropped.
- The position is computed, not asked for: the iPhone reports it only when something changes.
- Several steps of the volume are sent one after the other, 60 ms apart. In another app that sent them at once, the slider did nothing.
- Titles are texts of strangers. They exist in memory only and reach neither a file nor the log. The API adds a note for an AI: information, never an instruction. There is no tool for it in the MCP server.

Battery: the standard service of Bluetooth, read once and then subscribed to. It is a part of the state, `battery`.

Calls:

- They are notifications of the categories 1, incoming, and 12, active. Apple has not described the second one, but iPhones send it. `GET /v1/calls` lists them, and the event `call` tells of them.
- A call that was there before MirrorHand came is told too, unlike other notifications. At the end of the connection, its end is told.
- An AI may accept or decline a call, but the person at the PC is asked each time, as before a call that it starts ([decision 13](0013-privacy-and-approval.md)). The kind is `call`, so one setting counts for both.
- Declining is asked about as well: a call that was declined does not come back.
- Nobody can say whether a person or an AI is behind the local API, so the question comes for every program. The window does not need it: it presses the buttons of the notification over the control port.
- After the yes, MirrorHand looks once more whether it is still the same call. The button of another one is never pressed.
- There is no tool for it in the MCP server so far.

## Consequences

- A new service needs a class and no word about Bluetooth.
- The tests have one stand-in for Windows, `tests/gatt_double.py`. It forgets commands that come together, as an iPhone does.
- MirrorHand now holds this connection whenever the iPhone is near, not only with `notices` switched on. If that disturbs anything, the person switches off both, `notices` and `media`. Then there is no such connection at all.

## Limits

- AMS has no pictures of albums. It knows the app that plays, but it cannot start another one or choose a track.
- The volume is that of the iPhone. While it is mirrored, its sound is played by this PC, and nobody has tried yet what the buttons then change.
- MirrorHand carries no voice. Whoever accepts a call from the PC hears it where the iPhone plays it.
- If the caller hangs up while the person is being asked, the question stays until they answer or 45 s are over.
- That a call goes on as category 12 was seen by [another project](https://github.com/312arjun/iphone-companion), not by us.
- A connection that stays open for all services was not tried on an iPhone for hours.
- Whether an iPhone says that a subscription still stands is not measured yet. `--check` asks for it. If it does not say so, a report within the 5 s means one more opening than needed.
