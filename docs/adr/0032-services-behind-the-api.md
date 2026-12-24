# 32. The local API runs in a process of its own

Status: accepted, 2026-12-23. Tested with a drawn iPhone, not on a device.

## Context

The service sends the reports of a gesture every 4 to 12 ms. The iPhone takes a swipe for a different one if some of them come late. Python runs one thread of a process at a time, and the [local API](0017-local-api.md) has work that keeps it busy: packing a picture takes 17 ms, reading a screen 100 ms and more.

The API also has to work when a part is missing. Bluetooth may be off, no iPhone may be there, and the service may start again while the window and the studio stay open.

## Decision

- **A process of its own**, `python -m mirrorhand.backend`. The service starts it as soon as it has the control port.
- **It is a program like every other.** Pictures come from the shared memory, states and orders of the person go over the control port, and everything an AI does goes through a `Session` with masking, approval and journal. The process never touches Bluetooth itself. Since [decision 41](0041-messages-and-contacts.md) there is one exception: messages and contacts come over connections of their own, which carry no touches and no keys.
- **Its life hangs on a pipe.** When the input of the process closes, it ends its work and removes `api.json`. After a crash of the service, Windows ends it. A window of the studio and the installer of an update survive, because only the process itself belongs to the job object of Windows. The installer leaves the job of the window as well. We tried this with both jobs, one in the other.
- **After a crash it starts again**, with pauses from 1 to 30 s. The `status` of the control port says why it ended. Bluetooth goes on meanwhile.
- **Nobody can call themselves `human`** over the API. For the control port this name is the person: it stops the AI, and nobody asks before a message is sent. The window sends the touches of the person straight to the control port.
- **One session for each name.** The numbers of `look` count for the next `act` of the same name, and two calls with the same name wait for each other. Four sessions without work stay in memory, because each one holds a picture of the screen.
- **What the person starts has a name of its own**, for example «Skill wifi-off» or «Website test». The window shows it like an AI at work, a touch of the person ends it, and it has to ask before it sends or buys something. It does not begin while an AI is at work. After a touch nothing stays paused, because no AI waits for the person.
- **What the person wants at this moment comes first**: files, the clipboard, the connection test. An AI at work makes way until the person lets it go on.
- **A recording is a draft at first.** It runs once from the start before it is saved, and ends before a step that sends, buys or deletes something, because the person has just done that for real. Until then it exists only in memory.
- **A skill begins by itself only if nobody uses the iPhone.** Whoever holds it in their hand does not touch the PC, so the picture also has to be still for 10 s.
- **While the iPhone is a screen of this PC, every AI is paused.** Its touches would reach the PC, also the answer to its own question. If the person lets it go on, the fingers of the iPhone lose the PC at that moment.
- **One table with all settings**, `mirrorhand/settings.py`: name, values and default. A request with a mistake changes nothing. Modules read their file themselves, so each one also works without the API. After a change the service reads its part again, so nothing needs a restart. A new size of the picture has to wait until the iPhone stops mirroring.
- **An AI that nobody has used for a while needs the person again**, if the person wants that (`idle_pause`). The control port decides this, because no program can get around it. A question that nobody answers does not count as a sign of the person.

We compared:

| Way | Why not |
| --- | --- |
| Threads in the service | they share one interpreter with the gestures |
| A process for each request | takes about 0.5 s to start, and the numbers of a `look` would be lost |
| A worker process only for pictures and texts | two ways for the same data, and a mistake in the API would still end Bluetooth |

## Consequences

- One process more, with about 100 MB of memory once it has read a screen.
- A new state reaches the clients of the API over one more connection. That takes about 1 ms.
- What the API does for the person is one function in `backend.py`. A request without one answers `NOT_AVAILABLE`.

## Limits

- Everything that runs in this process ends with a crash: the chat, a page for files, the extra screen, and drafts that have not run yet.
- The protection of a draft goes by words on the screen. It misses a button without readable words, so the person has to know that a draft really acts.
- A skill that runs by itself counts as use of the iPhone. If one runs more often than `idle_pause`, no AI has to be let in again.
- A video or an animation that never ends keeps a skill from beginning by itself. The history names the reason.
- A program with the token of the API can answer questions for the person. See the limits of [decision 17](0017-local-api.md).
- Two programs that choose the same name share their numbers and wait for each other.
