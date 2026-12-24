# 41. Messages and contacts over MAP and PBAP

Status: proposed, 2026-12-24. Not yet tried on a device: tested with a stand-in that speaks like an iPhone, and with recorded packets of a real one.

## Context

The person wants to read and answer messages at the PC without looking for the app on the mirrored screen. An iPhone gives SMS and iMessage to a paired PC through MAP, and contacts through PBAP, see [decision 39](0039-own-services-instead-of-phone-link.md).

Nothing on an iPhone is more private. MirrorHand lets AIs use the iPhone, so it matters more than usual who gets what.

## Decision

**The way to the iPhone**

- `mirrorhand/obex.py` speaks OBEX, the language below MAP and PBAP, on any connected socket. It believes no length: a packet has at most 64 KB, an answer at most what its caller allows, and every answer has a time limit.
- `mirrorhand/rfcomm.py` opens the sockets. Python can do that on Windows without another package. Windows looks up the channel of a service, with a limit of 12 s.
- An iPhone can have one address as a keyboard and another one for MAP and PBAP. On the PC where this was written, it does. Windows puts both into one container, the way its settings show one device. MirrorHand reads that from the registry. If Windows knows no second address, it takes the first one for both.
- For reports of new messages, the iPhone connects to the PC. MirrorHand announces a service for that and accepts only the iPhone in use. If it does not come, MirrorHand reads the list every 30 s instead.
- `mirrorhand/messages.py` and `mirrorhand/contacts.py` each have one thread and one connection. A break is followed by pauses from 2 to 60 s. They run in the process of the [local API](0032-services-behind-the-api.md), so a slow answer never holds up a touch.

**What the person gets**

- Two switches in `settings.json`, `messages` and `contacts`. Both are off by default, and nothing is asked of the iPhone before that. Switching off forgets everything at once.
- One conversation for each sender. The iPhone lists only names, so the number comes later, with the text. An id goes on to be valid then, but never for somebody else than before.
- Everything stays in memory: at most 500 messages, and contacts without photos. No text, name or number gets into the log, an error, the journal, a report or a file. The tests search for them there.
- A message goes out once. If the connection breaks in the middle, the answer is `UNKNOWN_RESULT`, and nobody repeats it.
- MirrorHand never asks the iPhone to mark something as read. Only the person does that, because the sender may get a receipt. Whether reading a text does it anyway is open, see Limits.

**What an AI gets**, `mirrorhand/consent.py`

- Nothing unasked. Each reading needs a yes, and so does each search in the contacts.
- After the yes, a text that could hold a code, a password or a sign-in link is hidden as a whole, by the same rule as for [notifications](0018-notifications-and-devices.md). Other texts go through the [masking](0013-privacy-and-approval.md), and numbers become placeholders. It can send to somebody by the id of a number without knowing the number.
- Sending always needs a yes, also if the rule `send` is `allow`: that rule is for buttons on the screen, which the person can see.
- The question shows every recipient and the whole text. The yes is bound to both and to the iPhone. If one of them is different afterwards, nothing goes out.
- The person must be able to read all of it. A window has to say that it shows such a question to its end. Without one, nobody is asked, and the AI gets `NOT_SHOWN`. The [drawer](0047-drawer-beside-the-phone.md) does that: «Send» is there only after the last line. The card above the clock is too small, so it leads to the drawer.
- There is no new tool and no new step for AIs, see [decision 14](0014-three-tools.md). Only the local API has these requests.

We compared:

| Way | Why not |
| --- | --- |
| Read messages from the mirrored screen | slow, shows one conversation at a time, and marks it as read |
| The Bluetooth classes of Windows (WinRT) | one package more for each of them, and no advantage for these two services |
| One yes for a whole session | an AI could then fetch everything later on, for a purpose that the person has not seen |
| Ask with the first 300 letters of a message | the person would say yes to something they have not read |

## Consequences

- A window of somebody else has to do two things before an AI can send: show a question to its end, and say so. [API.md](../API.md#messages-and-contacts) has the two lines for that.
- Requests carry `person`. A program that shows the answer to the person sets it. Whoever has the token can set it too, just as they can answer questions already, see the limits of [decision 17](0017-local-api.md).
- An AI that reads three conversations asks three times.
- An AI misses harmless texts, for example those with the word «code».
- The process of the API opens Bluetooth connections now. They carry no touches and no keys.

## Try it on a device

`python -m mirrorhand.messages --check` goes through every step and says where it stops. It takes less than 30 s, sends nothing, marks nothing and prints only numbers, codes and lengths.

1. On the iPhone, open Settings > Bluetooth, tap (i) next to the PC and turn on Show Notifications and Sync Contacts.
2. Quit Phone Link.
3. Turn off `messages` and `contacts` in MirrorHand, because the iPhone serves one program at a time.

It asks for one text only, that of a message that was read before. With `--unread` it takes an unread one and says whether that has marked it as read.

## Limits

- **Nothing here has met a real iPhone.** The requests are byte by byte those that an iPhone 13 has answered in a recording of Fenpo. The announced service was tried on this PC, with an invented number and without a device. That the iPhone has a second address was seen in the registry only.
- The iPhone gives only the last 10 messages that came in. What was sent on the iPhone itself does not appear. Older ones stay only as long as MirrorHand runs.
- SMS and iMessage cannot be told apart.
- Of a group, only the sender is known. An answer goes to this one person and not to the group.
- Pictures come as the words «Attachment: 1 Image». E-mail addresses do not work as recipients.
- Reading one text has once taken 33 s. Meanwhile a message to send has to wait.
- **Not known: whether reading a text marks it as read.** MirrorHand fetches the text of every new message. If that marks it, all of them count as read as soon as `messages` is on, and their senders may get a receipt. `--check --unread` finds out with one message. Try that before you turn it on.
- Not known either: whether iMessage is reported at once as SMS is, and whether the ids of the iPhone stay the same after a break. MirrorHand does not rely on these two.
- Codes, passwords and sign-in links are found by rules. They can miss one.
- The iPhone may need to be paired anew if it knows the PC only as a keyboard.
- Two contacts with the same number: neither name is shown.
- The person sees a question only at the PC, so an AI cannot read or send while they are away. That is intended.
