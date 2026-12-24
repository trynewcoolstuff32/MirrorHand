---
name: instagram-story
description: Open the gallery for a new Instagram story. Choosing and publishing is left to you.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/instagram/story-from-latest-video.md, rewritten
---

# Gallery for a story

```act
open Instagram  # then "Your story" or "Deine Story"
tap "Your story"  # or "Deine Story"
expect "Add to story" "Zur Story hinzufügen" t=8
```

- It stops if a story of yours is running already: then the first touch plays it.
- In the editor, a touch on «Your story» publishes at once.
- Unsure names: «Deine Story», «Zur Story hinzufügen».
