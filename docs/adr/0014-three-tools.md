# 14. Three tools and a language of steps

Status: accepted, 2026-12-23. The tokens were counted on screens of an iPhone 14 Plus with iOS 26, the 0.2 s on a PC with nothing else to do. The server is tested as a program of its own, the steps with a drawn iPhone.

## Context

An AI pays for the same words again and again: it reads the description of every tool and all earlier answers with each of its steps. A picture of the screen costs it about 700 tokens, the text of the same screen 100 to 300.

Every call also costs a turn of the model, which takes seconds. With one tool for each kind of touch, «open Settings, go to Battery, turn a switch on, check it» needs four calls or more.

And an AI that does not know how far a call has come repeats it. Then it sends or buys twice.

## Decision

- There are three tools: `look` gives the screen as text, `act` runs steps, `zoom` gives a picture. A new ability becomes a step, not a tool.
- `act` takes a text with steps, separated by `;` or line breaks, such as `open Settings; tap Battery; set "Low Power Mode" on`. Skills, the console and the local API use the same language.
- One table in `mirrorhand/steps.py` holds all steps. The parser and the help text come from it, and a rule checks that [AGENTS.md](../../AGENTS.md#steps) names each of them.
- All steps are checked before the first one runs. Each one waits for its target and until the screen holds still. The first that fails stops the rest, and the answer says which are done and which are not.
- A step names what it touches by its text, by the number from `look` or by a point. A number belongs to one thing for the whole session and never moves on to another one.
- After the first time, `look` says only what is new. `act` ends with this news, so it needs no `look` after it.
- The screen is 500 units wide. `zoom` shows the whole screen with one pixel for each unit, so an AI can read a point from the picture.
- Errors begin with a short code that stays the same. After it stands what was there instead.
- One call may take 50 s, because some AI programs give up after 60. If a program stops waiting for an answer and sends the same steps again within 5 minutes, it gets that answer. The steps do not run twice.
- The server speaks the protocol itself, without a package. It is ready after 0.2 s.

## Consequences

- Several steps cost one turn of the model.
- What an AI has done can be read as one line, saved as a skill and run again without an AI, see [decision 12](0012-skills-and-recorder.md).
- An icon without a text is only a number in the list. The AI has to look at it once with `zoom` and can then give it a name for good.

## Limits

- The language has rules of its own, for example quotes around a text with a semicolon. A step that is written wrongly costs a call, but nothing has run by then.
- AI programs ask for permission for each tool. They cannot tell a harmless `act` from one that sends something. That is why MirrorHand asks on its own, see [decision 13](0013-privacy-and-approval.md).
- What the text recognition does not see is not in the list. Then only `zoom` helps.
