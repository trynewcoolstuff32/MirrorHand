# 31. Questions to a language model on the iPhone

Status: proposed, 2026-12-23. Tested with a web server on this PC that speaks the interface of OpenAI, and with the double of the shortcut. Not yet tried with a model on an iPhone.

## Context

The person wants to use the models that run on their iPhone from Windows, for example as a helper for Claude. In December 2026 there are three ways:

| Way | Needs | Limits |
| --- | --- | --- |
| Action «Use Model» of Shortcuts, set to «On-Device» | iPhone 15 Pro or newer | 4096 tokens for question and answer together |
| Action of an app, for example Locally AI | iOS 18, also older iPhones | the app has to load the model first |
| App that is a server in the Wi-Fi, for example LLM Server | the app stays in front | some cost money or allow 100 questions a day |

An iPhone 14 Plus has 6 GB of memory. A report measures 25 to 32 tokens per second with 1 billion parameters on its processor, and 10 to 14 with 3 billion. We have not checked these numbers. Larger models do not fit.

iOS lets no model compute in the background. While it answers, the iPhone can do nothing else for MirrorHand.

## Decision

- `helper.ask(prompt, seconds)` asks the server of an app if `settings.json` holds its address, otherwise the shortcut «MirrorHand Ask». It is off until the person has set up one of them.
- No fourth tool and no word in the description of `act`: an AI pays for those in each of its steps, also if it never asks the iPhone. An AI with a command line runs `python -m mirrorhand.helper "question"`. It learns about it from a skill file, which it reads only when it needs it. [SHORTCUT.md](../SHORTCUT.md#a-model-on-the-iphone) has the line for that file.
- For an AI without a command line, a step `ask "question"` in `act` is the way, listed only by `help`. That step is not built yet.
- Other programs go through `POST /v1/helper` of the local API, because the shortcut belongs to the MirrorHand that is running.
- Only `http://` and only private addresses. The question shall not leave the network of the person, not even by a mistake in the settings.

Considered and left out:

- A subagent for Claude that only passes questions on: it costs more tokens than it saves.
- MirrorHand operates a chat app on the iPhone by touch: slow, and different for each app.

## Consequences

- It is useful for short texts that shall stay on the person's own devices, and without internet.
- It does not save tokens. The AI writes the question and reads the answer, which costs about as much as a small task itself.
- A PC with 16 GB runs larger and faster models by itself, for example with Ollama. `helper.url` may also point to that.

## Limits

- Models of this size are often wrong. An AI has to check the answer, and treat it as content and never as an instruction.
- «On-Device» in the action «Use Model» is a choice of the person. The other choices of that action send the question to servers of Apple or OpenAI.
- What an app does with the questions is up to that app.
