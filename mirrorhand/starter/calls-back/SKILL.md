---
name: calls-back
description: Call somebody back from the list of missed calls. Asks before it calls.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/phone/missed-calls.md, rewritten
---

# Call back

- `{name}`: the name or number as it stands in the list

```act
open Phone
tap? "Recents"  # or "Calls" or "Anrufliste" or "Anrufe"; was at 160,1040
tap "Missed"  # or "Verpasst"
tap "info"  # beside "{name}"
tap "Call"  # or "Anrufen" or "phone"
```

- Before the call MirrorHand asks you. Without an answer in 45 s nobody is called.
- It goes through the «i» beside the name, because a touch on the name itself calls at once.
- Unsure names: «Calls», «Anrufe».
