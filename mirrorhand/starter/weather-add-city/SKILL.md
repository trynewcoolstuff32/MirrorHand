---
name: weather-add-city
description: Look up a city in the Weather app. Ends before it is added to the list.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/weather/add-city.md, rewritten
---

# Add a city to the weather

- `{city}`: what is typed into the search, for example Bern
- `{found}`: the line to touch in the list below it, as it stands there, for example Bern, Switzerland

```act
open Weather  # then "°"
tap? "menu"
tap "Search for a city or airport"  # or "Stadt oder Flughafen suchen" or "Search" or "Suchen"
type {city}
tap "{found}"
expect "Add" "Hinzufügen"
```

- It ends before the last touch: look at the page, then touch «Add» yourself.
- Unsure names: «Stadt oder Flughafen suchen».
