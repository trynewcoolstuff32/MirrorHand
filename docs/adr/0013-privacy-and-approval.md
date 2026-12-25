# 13. Placeholders for private data, a person approves risky steps

Status: proposed, 2026-12-23; who gets it and what ends a yes added on 2026-12-24. Not yet tried on a device: tested with invented screens and with Windows text recognition.

## Context

An AI that uses the iPhone sees what stands on it, and so does the company that runs the AI. The AI also reads text that strangers wrote: a message or a web page can try to make it send, buy or delete something.

Two wishes follow from that. Private data should be hidden before it leaves this PC, and a person should approve risky steps. Both have to work without sending the screen to anyone, and on every look and every touch.

An AI can also cut the connection that MirrorHand needs, with one touch on Bluetooth. It cannot undo that.

## Decision

Masking, `mirrorhand/privacy.py`:

- Fixed rules find phone numbers, mail addresses, cards, IBAN, social insurance numbers, codes and notifications. They read all texts of a screen as one, because a number may be spread over several elements.
- Private pieces become placeholders such as `[mail 1]`, the same one for the same value during a session.
- The AI lives on the masked side. Its steps are looked up on the masked screen. There is no function that turns a placeholder back into a text or an element, although the plan had one (`unmask`).
- A placeholder is never typed. The step ends with `HIDDEN`.
- A value that the AI knows from the person finds its placeholder, one value with each step. Codes are left out, because there are few enough to try them all.
- In doubt a piece is hidden and marked with «?». The transfer does not pause.
- Notification Center is known by its heading. The same words are also a row in the settings and a name in the menu of AssistiveTouch, and once hid these pages by mistake. So they do not count below a title with an arrow back, in a list with rows of the same size at the same distance, or below a symbol among other symbols. In doubt they count.
- `Masked` is a type of its own, so that a program can see whether a screen may leave the PC. Its picture is left out unless it is asked for.

Approval, `mirrorhand/guard.py`:

- `risk()` judges one step with the screen that is not masked. It looks at the name of what is touched, at its symbol and at the words around it, in five languages.
- The person reads a question that quotes the button and the deciding sentence. The answer is yes or no; nobody at the PC means no.
- For sending, calling, sharing and publishing the question begins with who gets it: the title of the chat, the names behind «To:» and «Cc:», the name on a contact card, the number, or the audience. If only the page has a name, it says «On the page». If nothing can be read, it says so.
- A yes counts for the recipient, the button and the content that the person has read, in full length, also where the question had to cut them. After the answer the screen is read anew. If one of the three is different, nothing is touched, the step ends with `CHANGED`, and the next try is a new question.
- In a chat the content is the message, for a call it is the name or number. For a mail, a form or a post it is the whole page. For everything else it is the text around the button, the title, and for a payment every price on the page.
- The clock, the battery, a keyboard, a hint that somebody is typing and new messages in a chat do not end a yes. A notification may cover the title: MirrorHand waits up to 7 seconds until it has gone. A title that could be read and no longer can never counts as the same. If nobody could read it from the start, all texts on the page count instead.
- The recipient is compared inside this program and shown to the person. The AI only gets the code `CHANGED`.
- Nine kinds of risk, each with `ask`, `allow` or `never`. The default is `ask`, also if the file with the settings is damaged.
- The kind `connection` stands for steps after which MirrorHand cannot operate the iPhone. It asks for every network and every Bluetooth device, because the guard does not know which ones MirrorHand uses.
- `kind()` gives the same answer without the settings. A recorded skill that is tried out stops there even before a step that the person always allows.
- Recognition joins and misreads things. So the guard also judges the line under the finger and the words that the AI has named, and it knows some buttons only by their place. A name that an AI has taught for a symbol is judged in addition, never instead.

Settings are two JSON files that only the person changes, by hand or in the studio. No step of an AI reaches them.

## Consequences

- Rules need no download, and on a screen with 80 lines they take 4 to 7 ms for masking and 8 ms for approval, on a PC that was fully busy with other programs.
- Rules know only what somebody wrote into them. On unknown lines 6 of 78 private pieces were still readable. On unknown everyday screens 3 of 60 risky touches were overlooked, on unusual ones 41 of 80 and 30 of 40. The sets and how they were made: [docs/PRIVACY.md](../PRIVACY.md).
- Text recognition adds its own mistakes. Of 270 risky touches on drawn screens that Windows had read, 36 were overlooked at first and 14 after work on those screens.
- Therefore the instructions for AIs have to say that the AI itself asks before a step that cannot be undone. The approval is a net below that.
- Whoever adds a step that touches something has to pass it through `risk()`, and whoever adds a way out of the PC has to mask it.
- Half of `guard.py` are lists of words. A new language needs its own in most of them.
- An AI can no longer type back a value that it sees on the screen. A task such as «copy the address into the form» needs copy and paste.

- After each yes the screen is read once more, which takes as long as one look.

## Alternatives

- Asking again at once if something has changed meanwhile. The AI chose the step for the old screen: it wanted to write to Anna, and a second question «To: «Ben»» in the same place would be answered out of habit. So the AI has to look first.
- Comparing the whole page for every kind. Then a new message, or anything that moves on a web page, would end each yes.
- Asking about every dialog with a cancel button. Tried: it asked 5 more questions about 59 harmless touches on everyday screens and found none of the touches that had been overlooked.
- Pausing at every doubt. Of the 10 uncertain pieces in the 719 test lines, 9 are private. Hiding all 10 is as safe as a pause, and nobody has to sit at the PC for it.
- Only pictures with black rows instead of texts with placeholders. Then the AI could neither name nor tap what is hidden.

## Limits

- Names, messages and photos are not hidden.
- All distances are meant for an upright iPhone. A screen that lies on its side is converted first. Of 1340 risky touches on our invented pages, turned on their side by a program, 6 are missed and 4 harmless ones asked about. Before, it was 9 and 5. No real app was tried that way.
- Return sends in many messengers, so `key enter` asks when the page has a field for a message. Its hint and the symbols beside it tell which one that is. The button «Aa» of Notes and an empty search with a microphone looked like one, and every Return in Notes asked. Since 2026-12-25 they do not count. With the iPhone on its side, Notes still asks: there its text stands in one line with the search.
- If Notification Center is rolled so far that neither its heading nor the clock is on the screen, its notifications are not recognised.
- A page can show many values and compare their placeholders.
- A button that hides what it does is not recognised.
- Two chats with the same title look the same. Pictures and voice messages in a chat are not compared, only texts.
- Which app it is does not stand in the question. On a web page, the names are those that the page shows, whoever gets it in truth.
- Windows often overlooks a short word that stands alone, such as «To:». In a mail the names above the subject are then taken instead, in a new message the question says that nobody can be read.
- A countdown inside a sentence, on a page that is compared as a whole, ends a yes. So does scrolling there.
- What the keyboard hides cannot be compared.
- Between the last look and the touch there is a fraction of a second.
- An agent that may run commands on this PC can change the settings, and with the key of the local API it can answer in place of the person.
- The complete lists are in [docs/PRIVACY.md](../PRIVACY.md).
