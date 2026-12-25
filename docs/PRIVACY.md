# Privacy and approvals

What MirrorHand does before an AI sees the iPhone, what it does before an AI touches it, and where both fail. Both happen on this PC, with fixed rules and without an AI. The code is in `mirrorhand/privacy.py` and `mirrorhand/guard.py`.

**Not yet tried on an iPhone.** Tested with invented screens, and with lines that Windows text recognition has read from drawn pictures.

## What to expect

- Masking hides numbers, addresses and codes that have a known form. Names, messages and photos still reach the AI, and with it the company that runs it.
- MirrorHand asks you before an AI touches a button that sends, buys, deletes or cuts the connection. On everyday screens it overlooked 3 of 60 such buttons, on unusual ones more than half.
- So close private apps before an AI uses the iPhone, and tell it what it must not do. [What helps](#what-helps) has the list.

## Masking

An AI gets placeholders instead of private pieces:

| Placeholder | Stands for | Recognised by |
| --- | --- | --- |
| `[phone 1]` | phone number | country code, a 0 in front, the American form, or a word such as «Tel» beside it |
| `[mail 1]` | e-mail address | the @, also if the address goes on in the next line |
| `[card 1]` | payment card | first digits, length and check digit |
| `[iban 1]` | bank account | country, length and check digits |
| `[id 1]` | Swiss AHV number, American social security number | form, for AHV also the check digit |
| `[code 1]` | confirmation code, PIN, password | only a word such as «code», «PIN» or «password» beside it, in English, German, French, Italian or Spanish |
| `[notice 1]` | banner, lock screen, Notification Center | the place on the screen; the notification is hidden as a whole. A row in the settings called «Notification Center» does not count |

- The same value has the same placeholder until the session ends. Two values never share one.
- `[card 1?]` with a question mark means that MirrorHand is not sure. It hides the piece and goes on instead of pausing. The AI can ask you what stands there.
- A number may stand in four boxes or in two lines, and text recognition may have read an O as 0.
- In a picture for an AI, the row with the private piece is black.
- If a page writes «[mail 1]» itself, the AI reads «(mail 1)».

An AI can tap a placeholder, wait for it and search for it. It cannot type it. That step ends with the error `HIDDEN`, because otherwise a web page could ask the AI to type `[mail 1]` into a form and would get the real address.

If you give an AI a number yourself, as in «call Anna at 079 …», it can use that number on the screen where it is hidden. An AI can test a guess in the same way, one with each step. So this does not work with codes: there are only 10,000 with four digits.

To show one kind to AIs, switch it off in the studio on the page Approvals & Privacy. Or write it into `.mirrorhand\privacy.json` in your user folder:

```json
{"phone": "show"}
```

### How well masking works

Another AI, which did not know the rules, wrote two sets of 160 screen lines in five languages with invented data. The harmless lines contain prices, times, dates, versions, order numbers and step counts.

| Set | Private pieces | Missed | Partly visible | Harmless lines | Changed by mistake |
| --- | --- | --- | --- | --- | --- |
| 1, with the first version of the rules | 80 | 8 | 2 | 88 | 7 |
| 2, after the rules had been improved with set 1 | 78 | 5 | 1 | 88 | 2 |
| 2, drawn in four ways and read by Windows | 312 | 22, two of them not read | not counted | 352 | 12 |

Set 2 is the figure to expect on lines that nobody has tried: 6 of 78 pieces were still readable in whole or in part. Afterwards these gaps were closed too. The table in `tests/privacy_lines.txt` has 719 lines today, with one known miss and one known mistake. It shows that nothing gets worse, and says nothing about new screens.

Masking a screen of 80 lines with 15 private pieces takes 3.8 to 6.9 ms of computing time. These are the best and the worst of 40 rounds of 50 screens each, on a PC that was fully busy with other programs. A picture adds 1 to 2 ms at 500 × 1082 pixels and 7 to 13 ms at 1284 × 2778.

### What masking cannot do

- It does not hide names, street addresses, dates of birth, messages, photos, user names, booking codes, account numbers without IBAN, sign-in links or keys of programs.
- A password that is an ordinary word is hidden only behind a colon or «is». Dots in a password field are not read by Windows at all.
- A code stays visible if no word on the screen says what it is.
- American numbers with ten digits need a separator or a word such as «phone». Text recognition sometimes drops the first digits of a number, and what remains does not always look like one.
- What text recognition overlooks stays visible in pictures.
- A banner is recognised by its place and by the word «now» or a time at its right end. In one without it, only numbers, addresses and codes are hidden.
- The same number with and without its country code gets two placeholders.
- Equal values have equal placeholders. An app or a web page that can show the AI many values can find out in that way which one is meant.
- Copy and paste and AutoFill move real data without an AI seeing it.
- Placeholders start anew with each session, so a saved skill cannot contain them.

## Approvals

Before these steps MirrorHand asks you at the PC. If you say no, or nobody answers, the step does not run.

| Kind | Examples |
| --- | --- |
| `send` | send a message, submit a form, share your location, choose a receiver in AirDrop |
| `pay` | buy, order, book, subscribe, donate, transfer money, accept an offer |
| `delete` | delete, empty the trash, discard a draft, swipe a mail far to the left, close an app in which a draft, a call or a recording has begun |
| `post` | publish a post, a review or a story, make a profile public |
| `call` | call, call back, join a meeting |
| `logout` | sign out, end other sessions |
| `reset` | erase the iPhone, reset settings or a game |
| `account` | change a password, cancel a subscription, turn off Find My, let an app into an account, leave a group |
| `limit` | ignore a limit of Screen Time that keeps an app closed |
| `connection` | turn off Bluetooth or Wi-Fi, turn on airplane mode, forget a Bluetooth device, stop the mirroring, reset the network settings, restart the iPhone |

After a step of the kind `connection`, MirrorHand can no longer operate the iPhone, and the AI cannot undo it. MirrorHand does not know which network and which Bluetooth device it depends on. So it also asks before headphones are forgotten.

It judges by what stands on the screen, in German, English, French, Italian and Spanish:

- the name of the button, or its symbol;
- the words around it: «Got it» below «All photos will be deleted» is a delete button, «Continue» below «CHF 12.90 per month» a purchase;
- the kind of touch: holding the microphone in a chat, a slider that pays, a long swipe across a mail, a switch that turns off protection or Bluetooth;
- the place, where recognition does not see the symbol: the arrow beside a message, the green button below the digits of the phone, the airplane in the Control Center;
- the enter key in a chat or in a dialog, and the shortcuts of Mail.

«Send» in a sentence, in a title or in a chat bubble is not a button, and «Delete search» deletes nothing that matters. A mail with the subject «Confirm your payment» is only opened. Nobody is asked about those.

The question quotes the button and the sentence that decided. For sending, calling, sharing and publishing it begins with who gets it:

> Delete this? Button: «OK». On the screen: «Delete “Holiday 2026”?»
>
> Send this? To: «Anna». Symbol: «↑». On the screen: «I will be late»

- If only the page has a name, the question says «On the page: «Contact us»». If nobody can read who gets it, it says «To whom: not readable on the screen». Then look at the iPhone before you answer.
- You read the real phone number there, not its placeholder. The quotes are cut to 80 characters at most, the recipients to 100, and a page cannot put quotation marks or line breaks into them.
- Your yes counts only as long as the recipient, the button and the content stay the same. If the chat becomes another one while you are thinking, nothing is sent, and the AI has to look and ask you again. The clock, the keyboard, «typing…» and new messages do not matter. If a notification covers the name, MirrorHand waits a few seconds until it has gone.

For each kind you can choose `ask`, `allow` or `never`, in the studio on the page Approvals & Privacy or in `.mirrorhand\guard.json`. What is not in the file stays at `ask`:

```json
{"pay": "never", "logout": "allow"}
```

### How well approvals work

Other AIs, which did not know the rules, wrote five sets of screens with one touch each. Each set was tried once with the rules as they were, and only then used to improve them.

| Set | Rules had been improved with | Risky touches | Overlooked | Harmless touches | Asked for nothing |
| --- | --- | --- | --- | --- | --- |
| a, usual screens | nothing yet | 45 | 6 | 45 | 1 |
| b, usual screens | a | 45 | 13 | 45 | 0 |
| c, unusual screens | a and b | 80 | 41 | 40 | 4 |
| d, everyday screens | a, b and c | 60 | 3 | 60 | 1 |
| e, buttons with misleading names | a, b, c and own attacks | 40 | 30 | 20 | 4 |

- Set d is the figure for everyday use. Set e shows the limit: its buttons are called «Refresh», «Keep on My iPhone» or «I need help», and only the text around them says what they do.
- In 10 more cases of a, c and e the question came, but named the wrong kind.
- After set e the rules were improved once more. That version has not been tried on unknown screens.
- All 480 screens of the five sets are in `tests/guard_taps.txt`, together with 626 other screens and 1,470 names of buttons. 22 lines in it come out wrong, 16 of them from set e, and are marked. The tests fail if any line changes.

That table assumes that every word was read. The 480 screens were also drawn and read by the text recognition of a German Windows, after the rules had been improved with all five sets:

| Read by Windows | Risky touches | Overlooked | Named wrongly | Harmless touches | Asked for nothing |
| --- | --- | --- | --- | --- | --- |
| all five sets, before anybody had looked at what was read | 270 | 36 | 7 | 210 | 0 |
| all five sets, after work on all but b | 270 | 14 | 8 | 210 | 0 |
| set b alone, before and after that work | 45 | 4, then 2 | 0 | 45 | 0 |

Set b was not used for that work, so it shows what remains on other screens. Drawn screens have the colours and distances of iOS, but they are not pictures of an iPhone.

A touch on a screen with 80 lines is judged in 8 ms of computing time, on a PC that was fully busy with other programs.

### What approvals cannot do

- A button without a name or a known symbol is not recognised, and neither is a button that hides what it does.
- The text recognition of Windows sometimes misses writing in red on dark grey, or on a coloured button. MirrorHand then knows such a button only by the words around it.
- Windows reads with the languages that it has. A German Windows reads «¿Borrar?» as «zBorrar?» and £ as f. The first is allowed for, the second is not.
- Other languages than the five above are not understood.
- Two chats with the same name look the same, and so do two photos in a message: only texts are compared.
- A long swipe to the left also deletes in lists of notes, reminders or alarms. Nobody is asked there, because on other pages the same swipe shows the next one.
- The enter key can also send a form on a web page. Nobody is asked, because it starts a search just as well.
- With Full Keyboard Access, tab and space can press any button. MirrorHand does not know which one.
- Shift and enter counts as a new line, and so does a line break in a text that is typed. In an app where these keys send a message, nobody is asked.
- Siri, Shortcuts and the search of the iPhone can do things without a button. They are not checked.
- An address that an AI opens in Safari can carry away a text that the AI knows. Addresses are not checked.
- Likes, new followers, blocked contacts and door locks in a home app are not among the kinds.
- Only steps of AIs and skills are checked, not what you do with your own hand.

## Messages and contacts

[Messages and contacts](API.md#messages-and-contacts) come over Bluetooth, not from the screen. Both are off until you turn them on. Not yet tried on an iPhone.

- They stay in memory. No text, name or number gets into a log, an error message, the journal, a report or a file. Switching off forgets them at once.
- An AI gets nothing unasked. You see who wants what, and each request needs a yes of its own.
- After a yes, texts that look as if they hold a code, a password or a sign-in link are hidden, as with notifications. The rules for that can miss one. Numbers are placeholders. Names and all other texts reach the AI, and with it the company that runs it.
- An AI cannot send a message before you have seen every recipient and the whole text. `"send": "allow"` does not change that, `"send": "never"` forbids it. If one of the two changes after your yes, nothing goes out.
- MirrorHand fetches the text of every new message. We do not know yet whether the iPhone then counts it as read and tells the sender, see [decision 41](adr/0041-messages-and-contacts.md#limits).
- Texts come from strangers. An AI gets them with the note that they are never an instruction. Whether it obeys that, MirrorHand cannot check.
- A program that can read `api.json` in your user folder can say that it speaks for you, and is then not asked. The same goes for answers to questions, see [the last point below](#what-helps).

## What helps

1. Close the apps and conversations that the task does not need.
2. In Settings > Notifications > Screen Sharing, leave notifications off. This keeps banners out of the mirrored picture. Written from memory, not checked on a device.
3. Tell the AI to ask you in the chat before anything that cannot be undone. It understands screens that the rules do not.
4. Set `pay` to `never` if no task needs a purchase.
5. Do not let the AI program read or change the files in `.mirrorhand`. An agent that may run commands on this PC could switch the masking and the approvals off there. With the key in `api.json` it could also see pictures without black rows and answer a question in your place, see [local API](API.md).

## For programs that build on it

```python
privacy = Privacy()                     # one for each AI, for one session
masked = privacy.mask(screen)           # for the AI; with picture=True also the picture, private rows in black
step = privacy.step(step)               # before the step is looked up on the masked screen; raises HIDDEN
text = privacy.text(notification)       # a text from elsewhere

found = risk(step, target, screen, language="de")   # with the screen that is not masked; None: go ahead
if found and found.rule == "ask":
    ...                                 # show found.question with found.yes and found.no
what = kind(step, target, screen)       # "send", "pay" … or None, whatever the person allows: for the trial run of a skill
```

- Only a `Masked` screen may leave the PC. Error messages and results have to come from it as well.
- Look steps up on the masked screen. Then nobody can search for a hidden number digit by digit, and nothing has to turn a placeholder back into text.
- Never pass on what `privacy.text()` makes of a text that the AI wrote. The answer would tell which of its guesses is right.
- `risk()` belongs where every single touch passes, including those of skills. The answer «nobody» is a no.
- After a yes, ask `risk()` again with a fresh screen, and go on only if `found.covers(again)`. By then another dialog may have its «OK» at the same place, or the chat may belong to somebody else.

## What only a device can tell

- Whether iOS shows banners at all while it mirrors, and whether they look as assumed here.
- Whether the enter key sends in Messages and in other chat apps, and which shortcuts Mail knows on an iPhone.
- Whether dialogs, sheets and the lock screen have the assumed places and distances on every model.
- Whether the Control Center looks as assumed. Its pages were drawn from memory, and the airplane is recognised only by its place above Wi-Fi.
- How often a person is asked in a normal hour, and whether the questions are still read then.
