---
name: timer-start
description: Start the timer of the Clock app with the time that was set there last.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/clock/set-timer.md, rewritten
---

# Start the timer

```act
open Clock  # then "Timers" or "Timer"
tap "Timers"  # or "Timer"; was at 435,1040
tap "Start"  # or "Starten"; then "Pause" or "Cancel" or "Abbrechen"
expect "Pause" "Anhalten"
```

- It cannot set another time: the wheels for hours and minutes have no names that a step could touch.
- Unsure names: «Starten», «Anhalten».
