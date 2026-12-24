# 26. Keyboard layouts of Apple

Status: proposed, 2026-12-23. Swiss German is measured on an iPhone with iOS 26. The other layouts come from published tables and have not been tried on an iPhone.

## Context

The PC sends key codes. The iPhone makes characters of them, with the layout set under Settings > General > Keyboard > Hardware Keyboard. So MirrorHand needs the way back, from a character to its key. Apple's layouts differ from those of Windows: `@` is Option+L on Apple's German layout and AltGr+Q on that of Windows.

Some characters have no key, such as emoji and other scripts. In a chat, Enter sends the message.

## Decision

- `mirrorhand/keymap.py` holds 32 layouts: 19 tables, and 13 that equal one of them or differ from it in a few keys.
- A character takes the way with the fewest keys. If two ways need as many, it is the accent followed by a letter or the space bar, because Swiss German was measured that way.
- A line break inside a text is typed as Shift+Enter. Only the step `key enter` presses Enter alone.
- A shortcut presses the key that carries the letter: Cmd+Z is another key on the German layout than on the American one. Digits are pressed without the Shift that French and Czech digits need. Cmd+3 would otherwise be Cmd+Shift+3, a screenshot.
- `delete` is another name for `backspace`, as on Apple's keyboards. The key that takes away the character to the right is `forwarddelete`, `forward_delete` or `del`.
- Typographic quotes, dashes and the ellipsis are typed as they are. If the layout lacks one of those in a text, the plain signs replace all of them.
- As soon as one character has no key, the whole text goes over the clipboard. One way through Safari takes a few seconds whatever the length, about as long as 400 typed characters ([ADR 19](0019-files-and-clipboard-over-wifi.md)). In parts, a text would need this way for every emoji in it.
- `split` still cuts a text into what can be typed and what cannot. It is for live typing and for apps that refuse Cmd+V, where at least the rest arrives. An emoji made of several code points stays in one part.

Considered and left out:

- Characters by their Unicode number: iOS has no such input.
- One block of data for each country: 13 of the 32 layouts would repeat another one.
- Keys whose character the sources disagree on, or that only a table for Windows names: they are missing in the table, so the text goes over the clipboard.

### Finding the layout

`detect(type_raw, read)` finds out which layout the iPhone uses. It types a line into an empty text field, reads it and deletes it again, until it is sure. If it is not sure after six lines, it gives no answer, and the person chooses from the list.

- A line holds three signs that differ between the layouts, between the words `euro` and `sport`. The letters of these words are on the same keys in all 32 layouts. Of 23,505 lines with signs only, Windows read nothing at all in 40 %. With the words around them, it was 0.7 % of 980.
- Any two layouts differ in at least two of the first four lines. A layout is the answer once every line fits it and two lines speak against each of the others. So one line that is read wrongly can cost the answer, but not change it. The tests try this with every pair.
- The last two lines are only typed if one could not be read. The tests lose each of the first four lines once with every layout, and it is found every time.
- The two keys that iOS swaps are not used, nor the key left of Enter that not every keyboard has.
- If two lines fit no layout at all, the search ends. The layout is then probably not in the tables.
- If the text field disappears, the search ends without another key, not even Backspace. It would delete something in the field where the cursor is then, such as the draft of a message. Keys of a line that is on its way still arrive there.
- What Windows confuses is part of the comparison: it reads § as s or 5, and £ as e or f, or it swallows it. Accents, capitals and the kind of quotes are not compared: Windows gets them wrong, and iOS changes some of them.
- If every line is read, 18 of the 28 different layouts need two lines, 2 need three and 8 need four. That is 37 keys on average and 54 at most, and as many times Backspace. Enter, Tab, the space bar, Cmd and Ctrl are not used.
- Of several names for the same layout, the first one is the answer: `de` for Austrian, `fr` for Belgian, `us-intl` for Brazilian, `se` for Finnish.

How often it works was measured on drawn pictures: 28 layouts with 20 kinds of pictures, in five fonts of Windows, five sizes and four pairs of colours. The list of what Windows confuses was made with pictures in other sizes. 532 of the 560 searches found the layout, 28 were not sure, none was wrong. 17 of the 28 belong to one kind of picture that cut off the lower part of the letters, so `read` has to show the whole line. On the drawn iPhone of the tests every layout was found, in its search and in a note.

### Two keys that are swapped

On an ordinary keyboard with the Swiss German layout, the key left of the 1 gives `<` and the key right of the left Shift gives `§`. On keyboards made by Apple it is the other way round. This happens before the layout is applied: HID code 0x35 becomes Apple's key 50, and 0x64 becomes key 10. [Another project](https://github.com/Saffsanity/sill/pull/449) describes the same for macOS. People who use the Hungarian layout with an ordinary keyboard report it for iPhone and iPad. So the tables apply it to every layout. Measured is Swiss German.

### Sources

The tables come from the [Unicode CLDR, version 42](https://github.com/unicode-org/cldr/tree/release-42/keyboards/osx), which names OS X 10.9 as their platform. U.S. International comes from [VS Code](https://github.com/microsoft/vscode/tree/main/src/vs/workbench/services/keybinding/browser/keyboardLayouts). Everything was read twice, once for `keymap.py` and once for `tests/apple.py`. The tests type with the one and read with the other. So they find a slip in reading, but not an error in the source. That is why other sources were compared:

| Layout | Name | How sure |
| --- | --- | --- |
| Swiss German | `ch` | measured on iOS 26: 114 characters |
| German, Austrian, French, Belgian, British, U.S. | `de`, `at`, `fr`, `be`, `gb`, `us` | every key as in VS Code |
| Italian, Spanish, Polish, Swedish, Finnish | `it`, `es`, `pl`, `se`, `fi` | every key as in VS Code |
| U.S. International, Brazilian | `us-intl`, `br` | two files of VS Code agree |
| Swiss French | `ch-fr` | as Swiss German, the three other keys as in xkeyboard-config |
| Icelandic, Norwegian, Danish, Portuguese | `is`, `no`, `dk`, `pt` | plain and with Shift as in xkeyboard-config, except for up to four signs |
| Romanian Standard | `ro-std` | plain and with Shift as in xkeyboard-config |
| Dutch, Czech, Slovak, Hungarian, Croatian, Slovenian, Turkish Q | `nl`, `cz`, `cz-qwerty`, `sk`, `sk-qwerty`, `hu`, `hr`, `si`, `tr` | single characters confirmed by handbooks and forums |
| Romanian, Brazilian ABNT2 | `ro`, `br-abnt2` | only CLDR |
| Latin American | `es-419` | known in part |

xkeyboard-config imitates Apple's layouts for Linux. With Option it often names another sign than CLDR. There CLDR counts.

CLDR has no table for Latin American on a Mac. `es-419` holds what the layout of Windows with the same name and reports about Apple's agree on. `<`, `>`, `|`, `°`, `\`, `~`, `^` and `` ` `` are missing there and go over the clipboard.

## Consequences

- Every report costs one round trip over Bluetooth, 3 to 12 ms. A character with a modifier takes four: modifier down, key down, key up, modifier up. An English text of 258 characters takes 344 reports, 13 characters in capitals take 48.
- One report carries the modifiers and up to six keys. So modifier and key could go down in one report and up in the next. That would make 304 and 26 reports. If iOS also accepts the next character without letting go in between, 266 and 14 are left. The order stays as it is until an iPhone has shown that no character gets lost. It is set in one place, `_reports`.
- A list of 32 names has to be offered to the person. A new iPhone gets the layout of the one that is in use. The first one gets what an iPhone begins with in the language of the keyboard in Windows, or `us` for a language without a layout here. That is a guess. The [connection test](../DOCTOR.md#the-connection-test) corrects it with `detect`, in the search of the iPhone. It sends the keys by their place, with `reports` in the command `type` of the control port.
- Finding the layout takes 130 reports on average and 189 at most if every line is read, so 0.4 to 2.3 s over Bluetooth. The time until the picture shows each line comes on top.

## Limits

- Apple may have changed single signs since OS X 10.9.
- Not tried on an iPhone: all layouts but Swiss German, shortcuts with digits on French and Czech layouts, and Shift+Enter in chats.
- The iPhone keeps a layout for each language of its keyboard. If the person switches the language, the layout can change with it.
- With Caps Lock on, the iPhone writes capitals. MirrorHand does not see that.
- `detect`, also as a part of the connection test, has been tried on drawn pictures only, with the German recognition of Windows. An iPhone may correct a line or complete it, and then there is no answer.
- `detect` can take a layout that is not in the tables for one that differs from it only in keys it does not press. Without its table, Slovenian would be found as Croatian.
- Corrections by iOS change what was typed. [ADR 19](0019-files-and-clipboard-over-wifi.md) sends texts with quotes and double hyphens over the clipboard for that reason.
