---
name: messages-reply
description: Write to somebody in an existing conversation of Messages. Asks before it is sent.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/messages/reply.md, rewritten
---

# Write a message

- `{name}`: the name as it stands in the list of conversations
- `{text}`: the message, in one line

```act
open Messages  # then "Edit" or "Bearbeiten"
tap "{name}"
tap "iMessage"  # or "¡Message" or "Text Message" or "SMS" or "Textnachricht"; was at 270,1040
type {text}
tap "up"  # or "send"; beside "add"
```

- Before the last step MirrorHand asks you. Without an answer in 45 s nothing is sent, and the text stays in the field.
- If a draft of yours stands in the field, it stops there.
- Unsure names: «SMS», «Textnachricht».
