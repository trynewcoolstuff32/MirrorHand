---
name: strava-feed
description: Read the newest activities of the people you follow on Strava.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/strava/friends-yesterday.md, rewritten
---

# Friends on Strava

```act
open Strava
tap "Home"  # or "Start" or "Startseite"; was at 50,1040
read
scroll down
read
scroll down
read
scroll down
read
scroll down
read
```

- Strava does not sort by time, so an activity of yesterday may stand further down than it reads.
- Unsure names: all German ones.
