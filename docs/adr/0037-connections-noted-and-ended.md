# 37. Mirrorings are noted, and an idle one can end by itself

Status: proposed, 2026-12-24. Tested with a pretended receiver only. Not yet tried on an iPhone.

## Context

Whoever shares a PC wants to know afterwards when an iPhone was visible on it, and which one. The journal ([decision 16](0016-journal-and-reports.md)) has only what AIs did.

A forgotten mirroring shows the iPhone to everybody who passes the PC. Apple ends an unused one by itself. But whoever watches a film does not touch anything for an hour either.

## Decision

The history:

- `connections.py` notes for each mirroring when it began, when it ended and which iPhone it was. It notes nothing of what was on the screen, and no address of the iPhone.
- The service looks at the receiver once per second. A mirroring is what the receiver takes for one. A locked iPhone or a short gap in the Wi-Fi does not end it.
- The end in the file is always the last time the mirroring was seen, written every 60 s and at its end. So there is nothing to repair after a crash.
- If nobody has looked for 10 s, the PC was asleep. Then the mirroring ended before that, whatever the receiver says for the first moments afterwards.
- If the same mirroring still runs 30 s after such a gap, the PC was only busy. Then a second line begins with the first look after the gap.
- The last 200 lines stay in `connections.json`. The person can delete one or all of them. The one that is running does not come back then.
- The setting `journal.on` counts here too: who wants no record of the sessions wants none of this either. A setting of its own would be one more to forget.
- Only the service writes the file. The API asks it over the control port, as with the apps of the notifications ([decision 36](0036-notifications-chosen-and-pressed.md)).

The end of an idle mirroring:

- The setting `idle_end` is 0, 5, 15 or 30 minutes. It is 0 from the start, which means never: nobody should lose a picture that they did not expect to lose.
- `idle.py` counts from the last input of the person or of an AI. An open question and a gesture that is still running count too. A new mirroring or a new setting begins anew.
- A film counts as use. Once per second, one of 16 pixels is compared with the picture before. Three changes of at least 0.5 % of the screen within a minute are a film. A clock, a blinking cursor and a banner that comes and goes are too small or too few.
- The mirroring ends as it does when the person ends it, so MirrorHand does not start it again by itself ([decision 34](0034-connect-again-by-itself.md)). The event `ended` tells the window why.

## Consequences

- Without the setting, no picture is read for this. With it, the service copies at most one picture per second.
- The name of an iPhone is on the disk in a second place. Whoever removes an iPhone from the list of devices has to delete its lines here as well.

## Limits

- Music without a moving picture does not count, and neither does a film that arrives black because it is protected.
- Whoever holds the iPhone in their hand and moves the screen less than three times a minute counts as away.
- The shares and numbers for a film are estimated, not measured on an iPhone.
- After a crash, up to 60 s are missing at the end.
- A mirroring of less than a second may be missing.
- The iPhone may be gone for some seconds before the receiver notices. These count as mirrored.
