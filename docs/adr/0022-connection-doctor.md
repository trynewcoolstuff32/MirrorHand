# 22. One chain of checks, one problem at a time

Status: proposed, 2026-12-23. The checks were tried on one PC with Windows 11. Turning on the radio, the connection test and the measured delay were not yet tried on a device.

## Context

If the iPhone cannot be seen or used, the cause can be in more than 20 places: Windows, the Bluetooth adapter, the pairing, the Wi-Fi, the firewall, the receiver, the lock screen. Many of them look the same from outside. «MirrorHand» missing in the list of Screen Mirroring can mean another Wi-Fi, a VPN, a firewall rule or a receiver that does not run.

Version 1 answered with an error code and a troubleshooting page. All of these have happened to us:

- The iPhone was connected but did not listen, because the pairing was stale.
- Windows had a rule that blocks the receiver, because somebody had pressed Cancel at its question.
- Typing took 84 to 900 ms for each key instead of 2 to 14, because other programs kept the processor above 90 % or had used up the memory.
- The picture broke off on a PC that had been busy for hours, because the iPhone got no answer for some seconds.
- An old copy still held the port.

## Decision

`mirrorhand/doctor.py`:

- One chain of 27 checks from the bottom to the top. The first problem stops it, and the later checks are «not checked yet». A wall of 15 errors with one cause helps nobody.
- Reading and judging are apart. The functions that read know nothing about right and wrong. Those that judge get plain values, so the tests can put every illness together without changing a PC.
- Everything is read at the same time, with 4 s for all together. What hangs stays in its own thread, and the next run waits for that thread and starts no second one.
- What cannot be read is a warning. It never stops the chain and is never called a problem.
- What has happened counts more than what we guess. If a picture has come through, the network and the firewall are fine, whatever their settings look like.
- Windows is asked directly: the firewall rules in the registry, the list of programs from the system, the radio through its own interface. That needs no administrator, no further package and no PowerShell.
- Repairs come in from outside as functions. Without one, the person gets the steps. Every change to the PC is a parameter, so the tests see what would happen.
- The doctor itself turns on Bluetooth, ends our own old programs and opens a page of the settings, nothing else. It never removes a pairing, never changes a rule that blocks or the kind of a network, and never closes the program of somebody else. It explains these steps.
- The Bluetooth delay is measured over the air, with up to five keyboard reports that say «no key is down». MirrorHand sends such a report only if there is something to let go, so one that says «too many keys at once» goes before it, which is no key. Both are sent as the person's own program and only while no AI is at work.
- MirrorHand and UxPlay need high priority, or the iPhone hangs up on a busy PC. Whether they have it stands in the same list of Windows as their names. Without it there is a warning, and a problem once the picture has stopped.
- Python needs a rule of the firewall too, because it serves files, the clipboard and the shortcut itself. The check `firewall` looks at both programs. For Python it only warns: picture and touch work without that.
- Processor and memory are checks of their own. Both make Bluetooth slow, and the largest program is named, which nobody could guess from «typing is slow».
- The command line repairs too, with `--fix`. The API is not there if an old copy keeps the new one from starting, and that is when it is needed.
- The connection test, in `mirrorhand/trial.py`, uses the search of the iPhone. It is there in every language, opens and closes with the same keys, has a field at a known place, and leaves the app behind it as it was.
- At its end the connection test asks for the keyboard layout with `detect` of [ADR 26](0026-keyboard-layouts.md). A new person never has to know which one is set. It comes after touching, because an empty field is needed and an earlier problem would only repeat itself. No answer is a warning: everything else works.
- A program gets the likely settings by name in `causes`, not only sentences. So a window can draw the right page without reading texts.

## Consequences

- A second problem shows only after the first is solved. The button «Fix problem» shortens this, because it goes on by itself as long as a program can help.
- Every new part that can fail needs a function that reads, one that judges and a row in [DOCTOR.md](../DOCTOR.md).
- We depend on formats that Microsoft does not promise, such as the text of a firewall rule. If one changes, that check becomes a warning and the others go on.
- The report contains names of networks and programs. Whoever shows it treats them as foreign text.
- The search remembers its last text. The test empties the field, but if it stops in the middle, `zylinder 2468 grün` may stand there the next time.

## Limits

- The Wi-Fi of the iPhone is not visible from the PC. The person compares the names.
- Firewalls of other makers are not checked. A rule for a port instead of a program is not recognised, and the doctor then reports a missing rule.
- A person who types into the iPhone in the half second of the measurement may get a letter twice.
- The names of some menus of iOS in German are from memory, see [Not tried yet](../DOCTOR.md#not-tried-yet).
