---
name: alarm-new
description: Open a new alarm in the Clock app and give it a name. Ends before the time is set and saved.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/clock/set-alarm.md, rewritten
---

# New alarm

- `{label}`: the name of the alarm

```act
open Clock  # then "Alarms" or "Alarm" or "Wecker"
tap "Alarms"  # or "Alarm" or "Wecker"; was at 190,1040
tap "add"  # then "Label" or "Beschreibung"
tap "Label"  # or "Beschreibung" or "Bezeichnung"
type {label}
```

- Turn the wheels to the time, then touch «Save» yourself.
- Unsure names: «Beschreibung», «Bezeichnung».
