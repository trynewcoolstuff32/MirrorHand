---
name: travel-time
description: Look up a place in Apple Maps and read its address, the distance and the time it takes by car.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/maps/save-directions.md, rewritten
---

# Travel time

- `{place}`: a name or an address

```act
open Maps
tap "Apple Maps"  # or "Search Maps" or "In Karten suchen" or "Search" or "Suchen"
type {place}
key enter
expect "Distance" "Entfernung" t=10
read
```

- Maps shows the first place that it finds. Check that it is the right one.
- Unsure names: «In Karten suchen», «Entfernung».
