---
name: whatsapp-reply
description: Write to somebody in an existing WhatsApp chat. Asks before it is sent.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/whatsapp/reply.md, rewritten
---

# Write in WhatsApp

- `{name}`: the name as it stands in the list of chats
- `{text}`: the message, in one line

```act
open WhatsApp  # then "Chats"
tap "Chats"  # was at 330,1040
tap "{name}"
tap 220 1040  # beside "camera" at 420,1040
type {text}
tap "send"  # or "up"; beside "add"
```

- Before the last step MirrorHand asks you. Without an answer in 45 s nothing is sent, and the text stays in the field.
- The field has no name, so it is found by the camera beside it. If a draft of yours stands in it, there is no camera, and the skill stops.
