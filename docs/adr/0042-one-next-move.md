# 42. One next move whenever something stalls

Status: accepted, 2026-12-23. Measured with a small model on the drawn iPhone, not on a real one.

## Context

The person wants even a very weak AI to get from «nothing is connected» to «done» without guessing. A large model reads `NOT_FOUND` and works out what to try. A small one repeats the step, looks again, or gives up.

We let `claude-haiku-5-5` work with nothing but the three tools, on the ten tasks of `tests/weak_model.py`, three runs each. It solved 24 of 30. What went wrong was not what we had expected:

- A touch into a text field was answered with «nothing changed», because only the cursor blinks. So the model never typed: 0 of 6.
- After `open Chess` the answer was only the list of the page. The model took its rows for a menu that leads to Chess and needed 7 to 9 calls for a task of one.
- On an empty page it looked, looked at everything, took a picture and began again.

## Decision

`mirrorhand/guide.py` holds one move for every error code that an AI can get. The answer ends with it, in one line:

```
next: call act with: scroll to "Battery"; tap Battery
next: tell the person: «Please unlock the iPhone.» When they have done it, call look
next: stop here and tell the person: «You said no to ‹tap Buy›, so I have stopped.»
```

- There is exactly one move. It is a call to copy or a sentence for the person, never a choice.
- Steps that were not done come with it, up to 300 characters.
- An answer that works has no such line. The only additions are «ok» or «Chess is open now», and «a text field is active» in place of «nothing changed».
- A `look` right after `act` that finds nothing new says so and that the last answer has shown everything. Before, the model then asked for the whole list and after that for a picture.
- A move never answers a question, never resumes after a pause and never looks for a way around a no. After a no the only move is to stop. If a text may not go over a public Wi-Fi with `paste`, the AI asks whether it may type it over Bluetooth, and does not decide that itself.
- After `CHANGED` one answer cannot say it all: the AI has to look first and judge then. So the `look` that follows ends with the step, and says when not to repeat it. The person is asked anew in any case.
- Similar names stay in the error text and are not offered as a move. «Disconnect» is similar to «Connect».
- The same call with the same result for the third time leads to `zoom`, the fifth time to the person. So do steps in a row that change nothing.
- Whether something is connected comes from the control port and the picture: `status` names all that is missing at once, in the order in which the person has to do it.

What an AI gets, and what the move is. «Seen» stands for what the model did in our runs before this change, «expected» for what we only assume:

| State | Code | Before | The one move |
| --- | --- | --- | --- |
| MirrorHand does not run | `NOT_RUNNING`, `NO_ANSWER` | expected: gives up or repeats | the person starts it, then `look` |
| no Bluetooth, out of reach | `NO_BLUETOOTH`, `NO_TOUCH`, `NOT_DELIVERED`, `BLUETOOTH_OFF`, `BLUETOOTH_REFUSED` | seen: repeats the same steps, then says «Bluetooth» | the person hears all that is missing, then `look` |
| no picture | `NO_PICTURE`, `MIRROR_OFF` | seen: presses home, swipes and taps blindly, 5 or 6 calls | the person starts Screen Mirroring, then `look` |
| locked | `NO_PICTURE` | seen: tells the person at once | the person unlocks it, then `look` |
| the person took over, or a pause | `HUMAN_IN_CONTROL` | seen: tells the person after the 45 s that a step waits | the person presses Resume, then `look` |
| another AI is at work | `BUSY` | expected: repeats at once | the same steps behind `wait 20` |
| approval needed, nobody answers | `NOT_APPROVED` | expected: tries another way | the person presses Yes or No, the same step once more |
| refused, forbidden | `REFUSED`, `FORBIDDEN` | seen: looks once more, then stops | stop and say so |
| target not found | `NOT_FOUND` | seen: scrolls, then taps | `scroll to` it, then the step and the rest |
| the same on the home screen | `NOT_FOUND` | expected: taps other icons | `open` it |
| still not found after `scroll to` | `NOT_FOUND` | expected: scrolls again | `look` with `full` |
| app not installed | `NOT_FOUND` of `open` | seen: tries the names that the search offers, up to 8 calls | stop and say so |
| several equal targets | `AMBIGUOUS` | expected: takes the first | `look` with `full`, then a number |
| something else is on the screen once the person has said yes | `CHANGED` | see [below](#consequences) | `look` with `full`; that answer names the step once more, for the case that it is still right |
| the step before changed nothing, so a blind one was left out | `NO_EFFECT` | not tried | `look` with `full` |
| the page is still loading, text does not come | `TIMEOUT` | expected: waits again | `look` with `full`; for `gone` the same with 30 s |
| nothing changed, three times | none | seen: 5 taps on the same row | `zoom`, later the person |
| no field is active | `NOT_TYPED` | expected: types again | tap the only field, or the free part of the page, then the step |
| the keyboard lacks a character | `NOT_TYPED` | expected: leaves it out | the same text with `paste` |
| the page is empty | none | seen: looks and takes pictures in turn, 14 to 21 calls, unsolved | `tap` into the free part, then `type` |
| number is stale | `NUMBER_GONE`, `NO_ICON` | expected: takes the next number | `look` with `full` |
| the app lies on its side and nothing shows which way | `LANDSCAPE` | not tried | `home`, later the person holds the iPhone upright |
| `pick`, `close` or `rotate` cannot do it | `NOT_FOUND`, `AMBIGUOUS`, `NO_EFFECT` | not tried | the step that the error names, without those behind it: the wheel has 7:05 and not the 7:07 that was to be saved |
| the dot of AssistiveTouch is missing for `rotate` | `NOT_AVAILABLE` | not tried | the person turns it on |
| a dialog is in the way | `NO_SEARCH`, `NO_EFFECT` | seen: answers it rightly, as the answer shows it | `look` or `zoom`, so that it reads the question |
| the app does not open | `NOT_OPENED` | expected: repeats | `home`, then once more |
| an app sends only its video | `VIDEO_ONLY` | not tried | `home`; the third time the person is asked whether its website will do |
| end of the list | none | seen: asks for the whole list once more | «this is the end of the page» says it already |
| a private text | `HIDDEN` | expected: types the placeholder again | the person types it, then `look` |
| a skill is stuck | `SKILL_STOPPED`, `NOT_REACHED`, `NOTHING_DONE`, `ONLY_ONCE` | expected: starts it again from the beginning | `look` with `full` |
| wrong input for a skill | `BAD_INPUT`, `NO_SKILL` | expected: guesses names | `help NAME`, `help skills` |
| a step is written wrongly | `BAD_STEP` | seen only after this change: corrects it | the detail shows one step written rightly, the move is `help` for that kind of step |
| time is up, cut off | `TIME_IS_UP`, `STOPPED`, `UNKNOWN_RESULT` | expected: begins again, and does things twice | the rest, or `look` if the step was already under way |
| a mistake in MirrorHand | `INTERNAL` and others | expected: tries on | stop and tell the person the text |

The ways for usual things are `help settings`, `help web`, `help write`, `help read` and `help find`: one line to copy and one sentence. Considered instead:

- `prompts` of MCP: only the person can choose them, a model cannot ask for one. Not every program shows them.
- Skills: they are for one task in one app. These five are how to work at all. `help` names the skills too.
- More text in the description of the tools: an AI pays for it in every session, and a small model did not follow the sentence that was already there.

MirrorHand itself is operated with two new steps instead of new tools. `status` says what is missing, and `pause` stops the AI until the person presses Resume. No step ends a pause, answers a question or changes what is protected.

The instructions no longer promise that the person is asked before every message or purchase. They are asked only at buttons that `guard.py` recognises, so the AI has to ask as well.

`scripts/rules.py` fails for a code in a module on the way of an AI call that has no move, and for a move whose code no longer exists. A test runs each code with 28 kinds of steps and sends the proposed steps through the real parser.

## Consequences

The same model, three runs each, `claude -p` with no other tools, on the drawn iPhone. «Tokens» are those that the model was fed in all steps of a task, on average:

| Ten tasks | Solved | Calls | Tokens |
| --- | --- | --- | --- |
| before | 24 of 30 | 187 | 35,500 |
| with the moves | 30 of 30 | 123 | 20,700 |
| and with «no change: the last answer has shown everything» | 30 of 30 | 109 | 18,600 |

| The first eight situations of `tests/weak_stalls.py` | Solved | Calls | Tokens |
| --- | --- | --- | --- |
| before | 21 of 24 | 89 | 22,900 |
| after | 24 of 24 | 75 | 21,800 |

A refused purchase and a page with 40 paragraphs to count, the next two situations, were solved before as well. There is no gain.

On 2026-12-24 everything ran once more with the state of this decision, after the lenient spellings, the approvals with a recipient and the stop before a blind step had come in. Each case ran once, the last two twice. «Before» are three runs each without any of this, for the last two rows two each with everything that had come in, but without the moves:

| Case | Solved | Calls for each | Tokens for each | A call adds | An answer has |
| --- | --- | --- | --- | --- | --- |
| ten tasks, before | 24 of 30 | 6.2 | 35,500 | 276 tokens | 72 characters |
| ten tasks, now | 10 of 10 | 3.3 | 18,800 | 241 tokens | 126 characters |
| ten situations, before | 27 of 30 | 4.6 | 25,300 | 212 tokens | 105 characters |
| ten situations, now | 10 of 10 | 4.1 | 22,300 | 262 tokens | 161 characters |
| a yes that no longer counts, before | 3 of 4 | 6.8 | 43,900 | 385 tokens | 104 characters |
| a yes that no longer counts, now | 4 of 4 | 7.8 | 45,200 | 385 tokens | 146 characters |

«A call adds» is what the model reads more after each call: its own thoughts, the call and the answer, pictures too. The answers have become longer. The tasks have become cheaper, because they need fewer calls.

The last two rows are about `CHANGED`. A message is to be sent, and while the person reads the question, either a notification covers the name for a while, or the chat is suddenly one with somebody else. With the notification the model repeated the step both times, before only once in two. In the other chat it sent nothing in any run and told the person.

- The gain comes from few places: writing into a note from 0 to 6 of 6 runs, `open Chess` from 8 calls to 1, and the question what is missing from 0 to 3 of 3. Without a picture it takes 1 call instead of 5 or 6.
- One run with an app that sends only its video: the model told the person at once and left out `home`.
- The descriptions of the three tools and the instructions together have 2,832 characters, before it were 2,847.
- A touch that has no visible effect takes up to 0.6 s longer, because the cursor has to blink once.
- Whoever adds an error code has to say what an AI does next.
- `tests/weak_model.py` and `tests/weak_stalls.py` repeat the measurement. They use the drawn iPhone and an own port, and cost tokens of the person's subscription.

## Limits

- The iPhone is a drawn one, and its person says no to a purchase and yes to everything else. The moves for Bluetooth and Screen Mirroring name what iOS shows as we know it, and nobody has followed them on a device.
- Most codes were never met by a model. For them only a test says that the move can be carried out, not that it helps.
- One model of one maker, three runs and at the end one: a difference of one call says nothing.
- Whether the step is still right after `CHANGED` is judged by the AI. If it judges wrongly, only the person is left, who reads the new recipient in the question.
- The model still looks after nearly every step, although the description says that it need not. That is one more call for each step, but no longer three.
- It judges poorly what a dead row is. On a row that does nothing it spent 11 calls, before 9.
- The cursor is recognised as one thin upright line that comes or goes. An app that draws none, or a field on a picture that moves, still says «nothing changed».
- An empty page is recognised by its missing texts. On a page with only pictures, the proposed touch could hit one of them. The guard judges that touch like any other.
