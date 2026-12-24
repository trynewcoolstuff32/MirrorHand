# 45. Saving what an AI has done as a skill

Status: proposed, 2026-12-23. This is a plan: none of it is built. The work was put off, because installing, connection, picture, control and the window come first.

## Context

An AI has just done something on the iPhone. The person wants to keep that as a skill, which then runs without any request to a model.

Much of it exists. A recording of the person's own touches already becomes a skill ([12](0012-skills-and-recorder.md)). The journal holds the steps of an AI and the screens before them. This is what the code can and cannot do today:

| Part | Today | Missing |
|---|---|---|
| Steps of a run | The journal has each step, its error and the screen before it | The screen after the last step, and a mark on steps that ran inside a skill |
| Typed texts | The journal has their lengths only, unless the person has turned on more | The text itself, as an example for an input |
| Approval | It ends when the button or the texts near it change | The name at the top of a chat is too far from the button to count, and the question does not say who gets the message |
| Trial of a new skill | The second run ends before a step that may send, buy or delete | Nothing |
| A skill that finds its target elsewhere | The answer has the old and the new line when the run goes on | A proposed line for the step at which a run stops |

## Decision

The plan, in the order in which it should be built:

1. A module makes a draft from the last run of one AI in the journal. It leaves out failed steps, mere looks and detours. It writes with the same code as the recording, so numbers and places become texts or symbols.
2. What is not certain gets the remark «please check» with a reason. As long as one is left, the draft cannot be saved.
3. Each typed text is proposed as an input with a name and an example. The person decides whether it stays an input. Passwords, codes and long numbers are always inputs, without an example, and never reach a file.
4. Before a step that sends, pays or deletes, the skill compares whom or what it is for with a remark in the file. If that cannot be read clearly, the skill stops and the person takes over. The question of the approval names the receiver.
5. The local API gets one draft under `/v1/draft`: make, read, change, try, save, discard. An AI may propose a draft, and only the person can save it.
6. An event offers the skill once after a run that ended well. A setting turns it off.
7. When a skill stops because a target is missing, the answer names the step, the reason and the likely new line. It is only offered if there is one clear candidate, and it is never applied by itself.

The examples in the third point stay in memory. The journal keeps lengths only, as before.

Every such skill is of the kind «local»: no requests to a model. The head of the file says so in its metadata, because other programs refuse unknown keys at the top.

## Consequences

- Nothing changes for the person until this is built. No route, event, setting or step was added.
- Whoever continues starts with the first point. It needs small additions to `journal.py` and `session.py`.

## Limits

- The kinds «mixed» and «intelligent» stay open. No step of the step language can ask a model. `helper.py` can ask one on the iPhone, but only the exchange uses it, and it is off by default.
- Whether the receiver can be read reliably in real chats was not tried on an iPhone.
- A text that an AI has pasted is not known afterwards. It would become an input without an example.
