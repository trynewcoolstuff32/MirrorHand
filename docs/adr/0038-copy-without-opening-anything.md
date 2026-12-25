# 38. Copy and paste without anything opening on the iPhone

Status: accepted, 2026-12-25. Tested on the PC with real connections, drawn pages and the real text recognition of Windows. Typing, Safari and reading the marked text were tried on an iPhone 14 Plus with iOS 26, see [Measured on an iPhone](#measured-on-an-iphone). The shortcut that stays awake has not been tried on one.

## Context

The person presses Ctrl+C in the window and Ctrl+V in another program, and the other way round. They expect what a Mac does with an iPhone: it works at once, and nothing shows. Until now, everything but a short typed text opened the search or Safari on the iPhone for some seconds, and the way to the PC started only on demand ([ADR 19](0019-files-and-clipboard-over-wifi.md), [ADR 30](0030-shortcut-as-bridge.md)).

Some things are fixed: no app of our own on the iPhone, no developer mode, no cable, no changes to Windows. Apple's Shortcuts app is allowed, set up once by the person. Two other projects we have read copy by themselves in both directions, but only with the developer mode. So there was no ready way to take over.

On an iPhone, 6 of 6 tries through the service arrived correctly, but slowly: 7.3 s for 639 characters to the iPhone, 6.3 to 8.7 s for a text to the PC. In the window it often failed. From its code and that of the service, we see these reasons:

- Ctrl+C there only offered the way to the PC. Whoever pressed Ctrl+V in Windows without taking the offer got what they had copied before.
- Copied in one app of the iPhone and pasted in another one with Ctrl+V, the older text of the PC came, because the window always sent that first.
- Whoever pressed Enter or typed on right after Ctrl+V ended the paste. MirrorHand took the key for a person who takes over.
- A cell of a table or a whole line ends with a line break. That alone sent the shortest text through Safari.

No program outside the iPhone hears that something was copied there. Only an action of a shortcut or a page in Safari can read its clipboard.

## Decision

### The ways and their time

Measured means: on our PC, or over Bluetooth on an iPhone in earlier tests. The rest is estimated.

| Way | Time | What shows on the iPhone |
| --- | --- | --- |
| Cmd+V alone, if the iPhone has the text already | estimated 0.1 s | nothing |
| Typing | measured 56 to 106 characters per second: 40 in 0.4 to 0.7 s, 400 in 3.8 to 7.1 s | the text grows in its field |
| Shortcut that is awake | measured 0.05 s for the part of the PC, estimated 0.3 to 0.6 s in all | nothing we know of |
| Reading the marked text | measured 0.1 to 0.3 s | nothing |
| Shortcut that has to be started | estimated 1 to 3 s | the search of the iPhone |
| Page in Safari | measured 6.3 to 8.7 s | Safari comes to the front |

### The order

From the PC to the iPhone:

1. If the iPhone has this text already, or something newer was copied there, only Cmd+V is sent.
2. Up to 40 characters are typed if the keyboard has them. The clipboard of the iPhone stays as it was.
3. If the shortcut is awake, it puts the text into the clipboard, and Cmd+V pastes it. Emoji, line breaks and any length are fine.
4. Up to 400 characters are typed. A line break at the end is left out: typed, it could send a message.
5. The shortcut is started. After that it is awake.
6. Safari.

From the iPhone to the PC, by itself after each Cmd+C or Cmd+X that the person presses in the window, or with `quiet`:

1. If the shortcut is awake, it sends exactly what was copied.
2. Otherwise the marked text is read from the picture. The answer says `read`, and the window has to say it too.
3. If there is any doubt, the answer is `NOT_QUIET` and the clipboard of Windows stays as it is.

Without `quiet`, the text always comes exactly: from the shortcut, or through Safari. What was read never passes for copied.

### By itself, and in the right order

- The control port tells the service when the person sends Cmd+C or Cmd+X. The keys of an AI do not count. So the window needs no change, and every other program for the person has it too.
- The newest thing counts, wherever it was copied. The number that Windows gives its clipboard shows whether anything was copied on the PC since.
- Keys that the person presses while something of theirs is being pasted wait until it is there, for 10 s at most. If it fails, they are forgotten: an Enter alone would send half a message. A touch still ends the paste at once. After a second Ctrl+V before the first one is over, the window itself keeps the keys behind both, because the service does not know of the second one yet. It forgets all of them if one of the two did not reach the app in front or took longer than 10 s, and what is typed until the last one is there as well. The drawer says that something is missing, unless it has to say what the person has to do on the iPhone. While a page is open on the iPhone or a file comes from there, a paste waits and keys do not.

### A shortcut that stays awake

- When there is nothing left to do, the PC does not answer `stop`. It leaves the question open for up to 15 s and then says `wait`. No shortcut knows this word, so it does nothing and asks again. The table in the guide has not changed, and a shortcut that is set up already can do it.
- It stays awake for 10 min after the last exchange, until Bluetooth goes, or until iOS ends it. `clipboard.awake` in the settings turns it off.
- It does so only if this PC or the automation of the iPhone has started it. Started by hand or from a share sheet it ends as before, because the person looks at it until then.
- If iOS has ended it, the PC sees the closed connection. If not even that has arrived, the PC notices after 3 s without a sign of life, and gives the same task to a new start. A file is saved once and not twice.
- Right after Cmd+C the iPhone may still have the text from before. MirrorHand asks up to three times within 1 s. It takes an answer at once if it resembles the marked text. What has been here before is not taken again if nothing marked confirms it: nothing new was copied then.

### Reading the marked text

`marking.py` finds the two handles by their colour and shape: a round knob, from which a thin line goes over the height of the text. The ground between them must be the ground beside them with some of that colour. It takes the colour away and lets Windows read the whole lines in two sizes. Then it keeps only the words inside the marking.

It has doubts, and says which, if:

- there is an address, a password, a code or a long number in the text. One wrong sign makes them useless, and nobody sees it.
- the two readings differ, a word is cut, something lies over the marking, or there is writing or an emoji that belongs to no word.
- a handle may hide what makes a letter another one. The first knob lies over the dots of an Ä, the last one over the tail of a g. So a text that ends with a, c, i, q or v always has a doubt, and one that begins with 3 as well: it may be an 8.

Two taps on a word mark it without the comma behind it. What stands right beside a handle and is lower than a letter does not count as the rest of a word.

Unless both handles are on the screen it reads nothing: the rest of the marked text is somewhere else.

On 500 drawn markings in three sizes, both designs and three colours:

| Result | Markings |
| --- | --- |
| Taken without a doubt | 387, with 7 wrong words of 5377. In 17 a line break is wrong |
| With a doubt | 104, most of them read correctly |
| Handles not found | 9 |

On 242 earlier pictures of real and drawn pages without a marking, it found none.

### Measured on an iPhone

With an iPhone 14 Plus, iOS 26 and a text field on a page in Safari:

| What | Result |
| --- | --- |
| To the iPhone: 6 texts with umlauts, emoji, line breaks and up to 683 characters | 6 correct. Typed in 0.5 to 0.8 s, through Safari in 6.3 to 6.8 s |
| To the PC through Safari: 5 texts | 5 correct, in 6.2 to 6.6 s |
| To the PC by reading: 58 markings in three fonts, four sizes and both designs | 50 correct, 8 with a doubt, none wrong |
| 9 markings that begin or end within a word | 9 with a doubt |
| To the PC by reading, in Notes: 6 markings, dark, yellow handles | 6 correct |

The first try read none of 5 markings. The knobs are 19 units wide and we had assumed 11. They have a soft shadow, a fifth of them lies over the line, and all but the last line are marked up to the right edge of the field.

### Faster typing, as an experiment

`type` takes `together`: up to six new keys go down in one report. With six it needs 0.7 to 0.8 reports for each character and not 1.1 to 1.2, which is about 1.5 times as fast. The keys of a report go up in number. [The driver that Apple has published](https://github.com/apple-oss-distributions/IOHIDFamily/blob/main/IOHIDFamily/IOHIDEventDriver.cpp) walks through the keys it knows and not through the bytes of the report, so letters in any other order could arrive mixed up. Nobody has tried it on an iPhone, so MirrorHand does not use it.

### Text on the picture

The tool «Copy Text» lets the person draw a frame on the picture, for apps that let nothing be marked. `from-screen` with `text` reads what is in it. A word counts if its middle lies in the frame, so nobody has to aim. A line that ends where the next word would not have fitted goes on without a line break. It is read and not copied, and a sign may be wrong.

### Pictures and the history of Windows

- `POST /v1/clipboard/from-screen` puts a part of the mirrored picture into the clipboard. It is as sharp as the mirroring and not the original.
- Win+V lists what comes from the iPhone, as it lists everything else the person copies. What looks like a password or a code stays out of it. As before, nothing goes to the cloud clipboard of Windows.

### Considered and left out

- Starting the shortcut in a way that shows nothing. Apple describes [the search](https://support.apple.com/guide/shortcuts/apd8a8ffb4ac/ios), and that shows. With Full Keyboard Access, a key combination can start a shortcut [according to a report](https://blog.ieasyclick.com/en/blog/ios-shortcuts-keyboard-control), but it changes what Tab, the arrows and the space bar do in every app. AssistiveTouch needs a mouse. An address that begins with `shortcuts://` brings the Shortcuts app to the front, and the Control Center covers the app.
- A key for Unicode numbers as on the Mac: we have found no sign of it on the iPhone. Option combinations are in our tables already, but no layout has a key for an emoji.
- Typing line breaks: Shift+Enter is untried in chats, and in a field with one line it may send.
- Reading as the only way: it cannot be sure about a password, and it does not know what lies outside the screen.
- Keeping everything from the iPhone out of the history: who uses Win+V expects to find what they have copied.

## Consequences

- What the person copies on the iPhone replaces what the clipboard of Windows had, as it does when they copy on the PC. If nothing certain can be had, it stays.
- `received` has `text` only for what was copied. A window that does not know `read` yet says nothing about a text that was read, and never something wrong.
- The iPhone keeps one request open while the shortcut is awake. We have not measured what that costs its battery.
- iOS 27 can start a shortcut [when a keyboard connects](https://www.macstories.net/stories/ios-and-ipados-27-review/13). MirrorHand is a keyboard, so the shortcut could be awake from the beginning and nobody would ever see the search.
- `received` and the answer of `from-phone` have a new field `read`, and `resume` at the control port has `keys`.

## Limits

- How long iOS lets the shortcut wait is unknown. Reports say until the lock or about 10 min. [Another project](https://github.com/Jeric-X/SyncClipboard/issues/565) found that iOS then shows a notification to tap, if the shortcut reads the clipboard at that moment.
- The look of the handles and of the marked ground was measured with iOS 26 on one iPhone: in Safari with blue handles, and in Notes with yellow ones, there only 6 times and only dark. In other apps and with an older iOS it may be different. Then nothing is found, and the exact way remains.
- Where a line wraps and where a paragraph ends is a guess: a line that ends early counts as the end of a paragraph.
- A marked text in more than one column is read across the columns.
- A wrong sign without a doubt happens, mostly at the last letter, which touches the handle. A comma or a full stop there can be missing, or one can become the other. An É at the beginning can lose its accent if the text has no other one.
- What was copied without marking it, for example with a button, comes only if the shortcut is awake.
- What was copied by touch, with the menu of the iPhone, is not noticed. After that, Ctrl+Shift+C fetches it, and Ctrl+V still pastes what the PC has.
- A key that waits is not shown in the window as waiting.
- A picture that iOS has changed on the way counts as new when it comes back from the iPhone.
