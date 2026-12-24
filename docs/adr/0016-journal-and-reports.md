# 16. A journal beside every step, reports as files

Status: proposed, 2026-12-22. Tested with invented pages, real files and Microsoft Edge without a window. The comparison also ran on 16 pairs of real screenshots. Not yet used with an iPhone.

## Context

An AI takes tens or hundreds of steps on the iPhone while nobody watches. If something goes wrong, the person wants to see what happened, and a developer wants to repeat it. Tokens and delays are invisible too, unless somebody writes them down.

The record contains pictures of a private phone. It is written beside every step, so it must not slow down or stop the AI. Claude and Codex can write at the same time, and both can be killed at any moment.

## Decision

- **One folder per session, one JSON line per step, one WebP file per screen.** A killed program leaves at most one torn line, and the rest stays readable. A person can open, rename and delete a session in Explorer.
- **A thread of its own writes.** The step only hands over what it already has. If the disk cannot keep up, the journal gives up pictures first and steps last, and it counts what is missing.
- **The open file is the lock.** Windows does not rename a folder with an open file in it. So no program cleans up a session that another one is writing.
- **Typed text is removed before it is written**, not when it is shown. What is not on the disk cannot slip into a report. The human can allow it in the settings.
- **The journal cleans up after itself:** 7 days, 500 MB, checked at the start and with every new session. There is no service and no scheduled task for it.
- **The replay is one HTML file** with the pictures in it. Its security policy names the hashes of one script and one style sheet, so nothing else runs. Texts from the iPhone get into the page as text and never as HTML.
- **The bug report is a draft on the disk.** The person reads it, changes it and publishes it. Texts from the iPhone stand in it as code, its pictures are listed at the top, and the name of the iPhone is left out.
- **Rules compare two screens, not a model.** Texts are matched in their order, and the pixels decide whether a difference is real. Up to 36 of 255 per colour does not count, because storing a picture changes the edges of letters by up to 30. If texts have moved together, the comparison goes on at their new place.

Considered and left out:

- SQLite: survives a crash as well, but needs a program to look inside, and the pictures would lie beside it anyway.
- A video of the session: one picture before and one after each step show the same with less data, and the finger can be drawn in.
- Pictures beside the page instead of in it: the page would be small, but it would break as soon as somebody moves it.
- Sending the report to GitHub: needs an access token, and nobody would look at the pictures first.

## Consequences

- Whoever runs steps passes the failed ones on too, and calls `flush` before reading a session.
- `replay.html` has to be shipped next to `report.py`.
- One more thread runs in every program that uses the iPhone. Waiting pictures take up to 130 MB.
- Reports stay until the person deletes them, because they may contain their work.
- Tests of the page start Microsoft Edge without a window. Without Edge, or if it takes longer than 60 s, that test is skipped.

## Limits

- Pictures can show what was typed. A word that the text recognition misreads is not recognised as typed.
- The files are not encrypted.
- A film or an animation counts as a difference.
- A list of words in five languages finds error messages. It misses some and takes an ordinary sentence for one now and then.
- With pictures of 50 kB each, a page for 499 steps has 33 MB and a comparison of two such sessions 66 MB. A detailed screen can take 200 kB.
- What only a device can tell is listed in [REPORTS.md](../REPORTS.md#what-only-a-device-can-tell).
