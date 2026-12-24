---
name: calls-missed
description: Read the list of missed calls. Calls nobody.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/phone/missed-calls.md, rewritten
---

# Missed calls

```act
open Phone
tap? "Recents"  # or "Calls" or "Anrufliste" or "Anrufe"; was at 160,1040
tap "Missed"  # or "Verpasst"
read
```

- A touch on a name in this list calls at once, so never tap one there: the «i» beside it opens the details.
- Unsure names: «Calls», «Anrufe».
