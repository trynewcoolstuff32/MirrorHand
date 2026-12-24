# 25. Schedule: skills run by themselves while MirrorHand runs

Status: proposed, 2026-12-23. Tested with a clock set by hand, real files and a process killed in the middle. Not yet tried with an iPhone.

## Context

A saved skill needs neither an AI nor a person. So it can also begin at a time of day, or every so many minutes.

Nobody may be looking then. A run that begins at the wrong moment takes the iPhone out of somebody's hand. One that begins twice can send a message twice.

## Decision

- **Only while MirrorHand runs.** Windows could start it with its Task Scheduler. But mirroring needs a person who starts it on the iPhone, so a program started at night would find nothing. A second place where runs are planned would also have to be cleaned up when MirrorHand is removed.
- **Missed is missed.** A run may begin up to 5 minutes late, because a message has just come in or another run is not over yet. After that it only goes into the history, with the reason. Good morning at noon helps nobody, and five of them after a weekend even less.
- **First the note, then the run.** The file says that a run has begun before it begins. If that cannot be written, nothing runs. So neither a crash nor a locked file leads to a second run.
- **One thread does everything.** It looks at the clock every 2 s and does the runs itself, one after the other. So two of them can never use the iPhone at once, and there is no lock to forget.
- **Each entry remembers up to when it is settled,** as Unix time. What was due since then and does not run is missed. This way MirrorHand needs no sign of life in a file to know that it was closed.
- **The calendar decides, not 24 hours.** The next time is computed from the date and the time of day of this PC. So half past seven stays half past seven when the clocks change. A turn of so many minutes goes by the time that has passed.
- **A clock can be wrong.** If it is set back by a little, nothing runs a second time. If the last run is more than one turn ahead, the clock was wrong before, and the entry starts anew.
- **The time zone is asked for at every look.** C programs, and Python with them, ask Windows only once. A laptop that has travelled would keep the old one until the next start.
- **No secrets.** The inputs are in a file that every program of the same user can read. An entry is refused if its skill needs a password, a PIN, a code, or a text that the recorder did not dare to save.

## Consequences

- `busy()` of the backend decides whether the iPhone is free. If it raises an error, no run begins.
- Steps that send, buy or delete something ask as in every other run. Without an answer in 45 s the run ends. Whoever wants such a skill at night has to allow these steps for it first.
- If a skill gets another name, its entries still have the old one. Their runs end with `NO_SKILL` until somebody changes them.
- The history holds the first line of the report, at most 300 letters. It is as well hidden as the session has made it.

## Limits

- Not checked on a device: whether an iPhone that locks itself stays mirrored, and what a run meets there.
- What was missed is counted for the last 7 days.
- A person who has been reading without touching anything for 10 s counts as not there. The run takes over the iPhone, and ends as soon as they touch it in the window.
- Two programs with the same folder would run everything twice. MirrorHand starts only once for each user.
