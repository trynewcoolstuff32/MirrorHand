---
name: weather-today
description: Read the weather of today and of the next days in the Weather app.
license: Apache-2.0
metadata:
  does: reads
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/weather/check-forecast.md, rewritten
---

# Weather today

```act
open Weather  # then "°"
expect "°" t=10
read
scroll down
read
```

- It reads the place that the app shows. If the app was left at its list of cities, it reads the list.
