---
name: reminders-new
description: Write a new reminder. Ends before it is saved.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/reminders/add-reminder.md, rewritten
---

# New reminder

- `{text}`: what you want to be reminded of

```act
open Reminders  # then "My Lists" or "Meine Listen"
tap "New Reminder"  # or "Neue Erinnerung" or "add"
expect "Title" "Titel"
type {text}
```

- It ends before the last touch: look at the page, then touch «Add» yourself. On iOS 26 this is the tick at the top right.
- For a day or a time, turn on the switch below the text first.
