---
name: mail-from
description: Search the Mail app for a sender and read the list of what was found.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/mail/search-sender.md, rewritten
---

# Mails from somebody

- `{sender}`: a name or an address

```act
open Mail  # then "All Inboxes" or "Alle Eingänge" or "Alle Postfächer" or "Inbox" or "Eingang"
tap? "All Inboxes"  # or "Alle Eingänge" or "Alle Postfächer"
tap "Search"  # or "Suchen"
type {sender}
key enter
read
```

- The search also finds the name in the text of a mail.
- Unsure names: «Alle Eingänge», «Alle Postfächer».
