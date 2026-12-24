---
name: morning-briefing
description: Read the weather, the events of today and the newest mails.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/workflows/morning-briefing.md, rewritten
---

# Morning briefing

```act
skill weather-today
skill calendar-today
skill mail-inbox
```

- It only reads. To send a summary to somebody, use messages-reply afterwards.
