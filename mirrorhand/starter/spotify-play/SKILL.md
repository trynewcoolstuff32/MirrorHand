---
name: spotify-play
description: Search a song in Spotify and play it.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/spotify/be-my-dj.md, rewritten
---

# Play a song

- `{song}`: the title as Spotify writes it
- `{artist}`: who sings it

```act
open Spotify
tap "Search"  # or "Suchen" or "Suche"; was at 190,1040
tap "What do you want to listen to?"  # or "Was möchtest du hören?" or "Was willst du hören?"
type {song} {artist}
tap "{song}" nth=1
```

- If an album has the same name as the song, it may open that instead.
- Unsure names: all German ones.
