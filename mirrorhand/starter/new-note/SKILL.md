---
name: new-note
description: Write a new note in the Notes app.
license: Apache-2.0
metadata:
  does: writes
  checked-on-iphone: "no"
  based-on: https://github.com/jfarcand/mirroir-skills, skills/apps/notes/create-note.md, rewritten
---

# New note

- `{title}`: first line of the note
- `{text}`: everything else, in one line

```act
open Notes
tap "edit"  # or "New Note" or "Neue Notiz"
type {title}
key enter
type {text}
```

- Notes saves while you type, so there is nothing to confirm.
