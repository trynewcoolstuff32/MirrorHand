# 11. One gate for every hand

Status: accepted, 2026-12-23. Tested with a real port and simulated hands.

## Context

Several hands want to use the iPhone: the person in the window, one or more AIs, skills and scripts. If two of them touch it at the same time, taps land in the wrong app and texts get mixed up. If an AI goes on while the person types a password, it may read or destroy something.

Each AI program starts its own MCP server. So the order must come from one place that all of them pass.

## Decision

- One program owns Bluetooth. Everybody else sends it orders over a port that only this PC can reach, `127.0.0.1:8765`, one line of JSON for each. The code is in `mirrorhand/control.py`.
- Each order needs the token from `%USERPROFILE%\.mirrorhand\token`, which is new after every start. A web page can send something to the port, but it cannot read the file. A connection that has not shown the token yet gets 5 s for its first line, once that has begun. There may be 16 such connections, then the oldest has to go.
- One gesture at a time. The next one waits.
- **The person wins.** If they touch the iPhone in the window while an AI is at work, its gesture ends at once and its finger is lifted. Every further order of an AI fails with `HUMAN_IN_CONTROL` until the person presses Resume. Even looking is refused, because they may be typing a password.
- An AI counts as at work for 20 s after its last order, because it thinks between two steps. One that wants to begin waits until the person has not touched the iPhone for 1.5 s.
- If no AI was refused meanwhile, the way is free again 60 s after the last touch of the person. So nobody has to press Resume for an AI that was no longer there.
- Everybody may press Pause. Only the person may resume, answer a question, disconnect the iPhone or end MirrorHand. They have the name `human`. In the programs of MirrorHand no name leads to it: `Link` takes a mark for the person and refuses this name from anybody else.
- The end of a skill lets everybody with its name go on, because a touch had stopped only that skill. So `Link` also refuses the names of such parts from a program outside: `Skill …`, `Website test`, `Extra screen` and `MirrorHand`. All names are compared and shown without characters that nobody can see.
- **A pause stays until the person lifts it.** What they have just started, such as a skill, gets in with `resume begin`. That looks and lets in at once, so a pause cannot fall in between. A part that pauses every AI itself, such as the extra screen, gives its name and can lift only this pause. If the person had touched the iPhone before, that touch counts again afterwards, and ends as every other one.
- **What an AI wants to do is meant for the iPhone that it has seen.** Once another one is in use, each of its orders fails with `CHANGED` until it has looked. That also holds in the middle of a list of steps. An open question disappears. The gate notes for each connection and each name which iPhone that was. A skill that begins anew has nothing in mind yet, so it need not look.
- One question to the person at a time. A second one gets `BUSY`. If the program that has asked is gone, the question is gone too.
- If a program disappears in the middle of a gesture, its fingers and keys are let go, and its waiting orders are dropped.
- An order that moves the iPhone is never sent twice. If the connection breaks in the middle, the answer is `UNKNOWN_RESULT`: look first, then decide.

## Consequences

- Whoever adds another way to use the iPhone gets all of this without a line of code: it only has to speak to the port.
- The person sees which program does what, because each one gives its name and its step.
- An AI has to live with an interruption at any step. The answer tells it how far it came.
- With each answer the gate says whether a busy PC may have changed the gesture. See [decision 9](0009-touch-screen-and-keyboard.md).

## Limits

- A connection that has sent nothing yet may stay open: the window is silent until the first touch. So a program without the token can push out such a connection of the window. The window connects again by itself, but a touch in between is lost.
- MirrorHand does not notice when somebody touches the iPhone itself. Only touches in the window count.
- A program that runs under the same Windows account can read the token and call itself `human`. The gate keeps honest programs in order, it does not stop malware.
- The local API passes the gate as well. It refuses the name `human` for steps, so clicks that come through it, such as those in VS Code, count as those of a program. They do not stop an AI.
