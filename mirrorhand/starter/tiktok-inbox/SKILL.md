---
name: tiktok-inbox
description: Read the TikTok inbox: messages, new followers and activity.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/tiktok/inbox-catch-up.md, rewritten
---

# TikTok inbox

```act
open TikTok
tap "Inbox"  # or "Posteingang"; was at 350,1040
read
tap "Activity & new followers"  # or "Aktivität und neue Follower"
read
```

- It never touches the word «Inbox» at the top: a setting of your privacy opens behind it.
- Unsure names: all German ones.
