---
name: mail-reply
description: Reply to the newest mail of a sender in the inbox. Asks before it is sent.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/mail/reply.md, rewritten
---

# Reply to a mail

- `{sender}`: the name as it stands in the inbox
- `{text}`: the reply, in one line

```act
open Mail  # then "All Inboxes" or "Alle Eingänge" or "Alle Postfächer" or "Inbox" or "Eingang"
tap? "All Inboxes"  # or "Alle Eingänge" or "Alle Postfächer"
tap "{sender}" nth=1
key cmd+r  # then "Re:" or "Aw:"
type {text}
expect "Subject*" "Betreff*"
tap "up"  # or "send" or "Senden"
```

- Before the last step MirrorHand asks you. Without an answer in 45 s nothing is sent, and the text stays in the field.
- The mail is marked as read.
- It answers with cmd+r, because the arrow for it has no name. Unsure: whether Mail on the iPhone knows this key.
- Unsure names: «Alle Eingänge», «Alle Postfächer».
