# 39. Own services instead of Phone Link

Status: proposed, 2026-12-24. Not yet tried on a device.

## Context

Windows brings Phone Link by Microsoft. With an iPhone it shows messages, notifications, contacts and calls. The question was whether MirrorHand should embed it, start it beside itself, or do the same by itself.

Phone Link uses services that every iPhone offers to a paired PC over Bluetooth:

| Service | For |
| --- | --- |
| ANCS (Apple Notification Center Service) | notifications |
| MAP (Message Access Profile) | reading and sending messages |
| PBAP (Phone Book Access Profile) | contacts |
| HFP (Hands-Free Profile) | calls |

These are published standards. Two projects with a free license have used MAP and PBAP with an iPhone from a Windows PC, and one of them has recorded the packets: [Fenpo and Brevdue](../../THIRD_PARTY.md#code-and-ideas-taken-from-other-projects).

## Decision

MirrorHand talks to these services itself. It neither embeds nor remote-controls Phone Link.

- **There is no public interface.** Phone Link offers other programs nothing to read its messages or to send one. The only way would be to operate its window, which breaks with every update.
- **It does not show the screen of an iPhone.** It does that for some Android phones only. MirrorHand would still need everything it has.
- **It is closed.** Nobody can check what it does with the messages, and we could not repair or test it.
- **It gets in the way.** While Phone Link is connected to the iPhone, Windows refuses MAP to others with the error 10048, and notifications do not come either. Contacts still work.
- **It would be a second setup for the person**, with a pairing of its own by QR code and with a Microsoft account. MirrorHand is already paired.

Calls stay out. Their sound on the PC needs an interface of Windows that Microsoft releases for single programs only, with an unlock code. A program without that code can neither hear nor speak.

If Phone Link holds the connection, the [doctor](../DOCTOR.md#phone-link) says so and offers to end it. It does that only after a click on the button for it.

## Consequences

- One pairing, one program and one list of approvals for everything.
- What an AI gets of a message, MirrorHand decides, see [decision 41](0041-messages-and-contacts.md).
- Protocols that Phone Link brings along have to be written and kept up here: OBEX, MAP and PBAP, about 1500 lines.
- Whoever uses Phone Link with the iPhone has to choose.

## Limits

- What stands here about Phone Link beside an iPhone was measured by others, with an iPhone 13 and with a newer one. Nobody has tried it with MirrorHand yet.
- An update of Phone Link or of iOS can change who gets the connection.
- Phone Link can do things that MirrorHand cannot: it shows calls, and it is supported by Microsoft.
