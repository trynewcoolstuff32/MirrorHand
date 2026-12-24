---
name: calendar-new
description: Open a new event in the Calendar app and type its title. Ends before day and time are set and saved.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/calendar/create-event.md, rewritten
---

# New event

- `{title}`: the title of the event

```act
open Calendar  # then "Today" or "Heute"
tap "add"  # then "Title" or "Titel"
tap "Title"  # or "Titel"
type {title}
```

- Set the day and the time, then touch the tick or «Add» yourself.
