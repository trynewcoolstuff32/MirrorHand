---
name: messages-recent
description: Read the list of conversations in Messages: names, times and last messages.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/messages/read-unread.md, rewritten
---

# Recent messages

```act
open Messages  # then "Edit" or "Bearbeiten"
read
```

- It opens no conversation, so none is marked as read. It does not say which ones are unread.
