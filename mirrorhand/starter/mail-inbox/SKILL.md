---
name: mail-inbox
description: Read the newest mails in the inbox: sender, time, subject and first lines.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/mail/read-unread.md, rewritten
---

# Inbox

```act
open Mail  # then "All Inboxes" or "Alle Eingänge" or "Alle Postfächer" or "Inbox" or "Eingang"
tap? "All Inboxes"  # or "Alle Eingänge" or "Alle Postfächer"
read
scroll down
read
```

- It opens no mail, so none is marked as read. It does not say which ones are unread.
- Unsure names: «Alle Eingänge», «Alle Postfächer».
