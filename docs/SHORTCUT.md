# The shortcut «MirrorHand»

One shortcut on the iPhone makes files and the clipboard go to the PC and back without Safari in between. You set it up once. It asks the PC what to do, so it never has to change when MirrorHand gets better.

**Not yet tried on an iPhone.** Tested so far: the PC side, with a program that carries out the table below step by step. [What only a device can tell](#what-only-a-device-can-tell) lists the open points.

You can use MirrorHand without it. Files and long texts then go through a page in Safari, see [SHARING.md](SHARING.md). That takes a few seconds longer and brings Safari to the front.

## What you get

| You do | What happens |
| --- | --- |
| Drop files on the MirrorHand window | Pictures and videos land in Photos, everything else in Files |
| Paste a long text or a picture from the PC | It is in the app that is open on the iPhone |
| Share something on the iPhone, then tap «MirrorHand» | It lies in «Downloads» on the PC and in its clipboard, so Ctrl+V pastes it. Several files at once are fine |
| Copy on the iPhone, paste on the PC | MirrorHand gets the clipboard of the iPhone. While the shortcut [is awake](#it-stays-awake), nothing opens there |
| Start the shortcut yourself, for example with a double tap on the back of the iPhone | The PC gets what you copied last |
| Come home with the iPhone | A notification says that it is connected, if you add the [automation](#a-notification-when-the-iphone-connects) |

## Set it up

The commands on this page begin with `python`. If you run MirrorHand from source, go into its folder and write `.\.venv\Scripts\python.exe` instead.

You need iOS 18 or newer, the PC and the iPhone in the same Wi-Fi, and Apple's cloud drive turned on (iPhone settings, under your name). Without it, iOS cannot save files from a shortcut on its own. In Windows, the Wi-Fi must be a [private network](#your-wi-fi-must-be-private).

### Your Wi-Fi must be private

Windows sorts every network into «private» or «public», and often calls your own Wi-Fi public until you say otherwise. In a public network the shortcut cannot reach the PC, and files go through Safari instead.

If it is your own Wi-Fi, open Windows Settings > Network & internet > Properties > Network profile type and choose Private network. MirrorHand notices that within 30 s. Do not do this in a café, a hotel or a school.

If the Wi-Fi has to stay public, you can allow the shortcut in this one network with `python -m mirrorhand.bridge --public yes`, and take that back with `--public no`. Everybody in that network can then try to connect, though nobody gets an answer without your key.

### Two ways

There are two ways to get the shortcut. By hand it takes about 20 minutes. Or [your AI agent builds it](#let-an-ai-agent-build-it) through MirrorHand while you watch.

### 1. Build it

Open the Shortcuts app, tap «+» and name the shortcut `MirrorHand`. Add the actions in this order: find each one with the search field at the bottom, then tap it, or touch and hold it and drag it to its place.

A dot means that the action stands inside the one above it. A bold number stands for the result of that step: tap the field, then «Select Variable», then the result below that action. Shortcuts fills in some fields by itself, and not always with the right result.

| Step | Action | Settings |
| --- | --- | --- |
| 1 | Text | leave it empty for now |
| 2 | Get Contents of URL | URL: **1** |
| 3 | Text | **1** and **2**, with nothing in between |
| 4 | Generate Hash | SHA256 of **3** |
| 5 | Text | **2** and **4**, with nothing in between |
| 6 | Set Variable | `Out` to `Shortcut Input` |
| 7 | Repeat | 1000 times |
| 8 | · Get Contents of URL | URL: **5** |
| 9 | · Get Dictionary Value | value for `do` in **8** |
| 10 | · If | **9** is `stop` |
| 11 | · · Stop Shortcut | |
| 12 | · Get Dictionary Value | value for `url` in **8** |
| 13 | · Get Contents of URL | URL: **12** |
| 14 | · If | **9** is `save` |
| 15 | · · Save File | **13**. Turn off «Ask Where to Save» and choose a folder |
| 16 | · If | **9** is `photo` |
| 17 | · · Save to Photo Album | **13** |
| 18 | · If | **9** is `copy` |
| 19 | · · Copy to Clipboard | **13** |
| 20 | · If | **9** is `text` |
| 21 | · · Text | **13** |
| 22 | · · Copy to Clipboard | **21** |
| 23 | · If | **9** is `notify` |
| 24 | · · Show Notification | **13**. Under «Show More»: Title `MirrorHand` |
| 25 | · If | **9** is `clipboard` |
| 26 | · · Get Clipboard | |
| 27 | · · Set Variable | `Out` to **26** |
| 28 | · If | **9** is `send` |
| 29 | · · Repeat with Each | item in `Out` |
| 30 | · · · Get Contents of URL | URL: **5**. Under «Show More»: Method `POST`, Request Body `Form`, one field of the type File with the key `file` and the value `Repeat Item` |

Every «If» brings an «Otherwise». Leave it empty.

On an iPhone in German, the names are these. Those in brackets we have not found in Apple's guide, so search for that word.

| English | German |
| --- | --- |
| Get Contents of URL | Inhalte von URL abrufen |
| Show More, Request Body, Form, File | Mehr anzeigen, Haupttext anfordern, Formular, Datei |
| Generate Hash | (Hash) |
| Set Variable, Select Variable | Variable konfigurieren, Variable auswählen |
| Repeat, Repeat with Each, `Repeat Item` | Wiederholen, Wiederholen mit jedem, `Objekt wiederholen` |
| Get Dictionary Value | Wörterbuchwert abrufen |
| If, Otherwise | Wenn, Sonst |
| Stop Shortcut | (stoppen) |
| Save File, Save to Photo Album | (sichern) |
| Copy to Clipboard, Get Clipboard | In die Zwischenablage kopieren, Zwischenablage abrufen |
| Show Notification | Mitteilung anzeigen |
| Run Shortcut | Kurzbefehl ausführen |

### 2. Put it into the share sheet

Tap the name of the shortcut, then «Details», and turn on «Show in Share Sheet». Under the types it accepts, leave Files, Images, Media, PDFs, Text and URLs. «If there's no input» stays on «Continue».

### 3. Connect it with your PC

Tap into the empty text of step 1 on the iPhone. Then run this on the PC:

```powershell
python -m mirrorhand.bridge --type
```

MirrorHand types the address of your PC and a key into the field. The key belongs to this iPhone alone. Do not show it to anyone, and leave step 1 out of screenshots.

### 4. Start it once

Tap the shortcut. It now tests itself. iOS asks whether it may contact your PC, use the clipboard and save a file. Choose «Always Allow» each time.

At the end a notification says «Set up». In Files there is a small file `MirrorHand.txt`, which you can delete. From now on MirrorHand uses the shortcut. The first picture you send makes iOS ask once more, for Photos.

For many files at once, turn on Settings > Apps > Shortcuts > Advanced > «Allow Sharing Large Amounts of Data».

### Let an AI agent build it

Tell your agent: «Build the shortcut from docs/SHORTCUT.md on my iPhone through MirrorHand». These rules are for the agent:

1. `open` the Shortcuts app and work through the table from top to bottom, one action at a time. Type the name of the action into the search field and take the hit with exactly this name. Several names begin alike.
2. `look` after each action and compare it with its line in the table: the right place, the right variable, the right word. Correct it before you go on.
3. Do not type the address and the key yourself, and do not read them aloud. `python -m mirrorhand.bridge --type` does step 3 once the cursor is in the empty text.
4. At the end, scroll through the whole shortcut once and compare all lines with the table.
5. Never tap «Allow» or «Always Allow», and never create a link. Tell the person what iOS asks, and wait.
6. Never run `--public yes` and never change the type of a network. Only the person knows whose Wi-Fi it is.

## A notification when the iPhone connects

In the Shortcuts app, open «Automation», tap «+», then «Bluetooth». Choose your PC, «Is Connected» and «Run Immediately». As the action, choose «Run Shortcut» with `MirrorHand`.

The PC decides what the notification says and whether there is one. After an interruption of less than 10 minutes there is none. The switch «Notify on the iPhone» in the settings of MirrorHand turns off all notifications of the shortcut. It appears there as soon as the shortcut works.

If your PC is missing in the list of Bluetooth devices, take «Wi-Fi» and the name of your network instead. On iOS 27, take the trigger «Keyboard»: for the iPhone, MirrorHand is one. Whether it lists the PC is not tried yet.

## It stays awake

The first copy starts the shortcut, and you see the search of the iPhone for 1 to 3 s. After that the shortcut waits for the next one, and nothing opens any more. What you copy with Ctrl+C in the window is then on the PC by itself, exactly as it was copied. With the automation above, it is awake as soon as the iPhone is connected.

It ends 10 min after the last copy, when Bluetooth goes, or when iOS ends it, for example with the lock. The next copy starts it again. If you start it yourself or from the share sheet, it does its work and ends at once.

To turn this off, set `clipboard` in `%USERPROFILE%\.mirrorhand\settings.json`:

```json
{"clipboard": {"awake": false}}
```

## Without the PC window

- **Back Tap:** Settings > Accessibility > Touch > Back Tap > Double Tap > MirrorHand. Copy something, tap the back of the iPhone twice, press Ctrl+V on the PC.
- **Action button:** Settings > Action Button > Shortcut > MirrorHand.
- **Control Center:** touch and hold an empty spot, «Add a Control», «Shortcut».

## A link for others

A finished shortcut can be passed on as a link, which installs it with two taps. Only you can create it, because it is published under your Apple account.

1. Duplicate the shortcut and empty the text of step 1 in the copy. **The key must not be in it.**
2. In «Details» under «Setup», add an import question for step 1.
3. Tap «Share», then the entry that copies a link.

Everybody who has the link can read the whole shortcut. In the public record of another shortcut we found its name, its actions and two unreadable identifiers, but no name of a person and no mail address.

## How it works

1. The shortcut asks the PC for a random address that is valid once and for 60 s.
2. It appends the SHA-256 of its key and this address. The PC computes the same and compares. The key itself never leaves the iPhone: it stands behind the `#`, a part that programs do not send.
3. It asks «what shall I do?», gets one word and an address, fetches what is there, does it and asks again. That question is the receipt.
4. When there is nothing left to do, the PC leaves the question open for up to 15 s and then says `wait`, so the shortcut asks again. Once it need not stay awake, the PC says `stop`.

| Word | What the shortcut does |
| --- | --- |
| `save`, `photo` | saves the file in Files or in Photos |
| `copy`, `text` | puts a file or a text into the clipboard |
| `notify` | shows a notification |
| `clipboard` | takes what is in the clipboard |
| `send` | sends what it has, one thing after the other |
| `ask` | asks a model, see [below](#a-model-on-the-iphone) |
| `wait` | nothing: it does not know this word, and asks again |
| `stop` | ends |

MirrorHand starts the shortcut through the search of the iPhone, as you would. If it does not answer within 6 s, or is silent for 20 s, MirrorHand takes the way over Safari for whatever is missing. What has failed twice in a row is not tried again for an hour, or until you start the shortcut yourself. More than 100 MB go through Safari at once, because a shortcut holds a file in memory.

## Security

- **Only your iPhone.** The PC answers an iPhone it knows, with the right key, from one address per run. Everyone else gets no answer.
- **Only your network.** The PC listens on port 8767 only after you have made a key, only at a private address, and only in a network that Windows treats as private. A public one stays closed unless you have [allowed that very network](#your-wi-fi-must-be-private). MirrorHand asks Windows whenever its address changes, and every 30 s.
- **Nobody can block it by being slow.** A connection has 5 s to begin its question and 5 s to finish it. If all 64 places are taken, the oldest one that has asked nothing makes room.
- **Nothing is overwritten or opened.** Files from the iPhone get a harmless name, a new one if it is taken, and the mark of the web. Windows treats them like downloads.
- **The PC cannot make the iPhone do anything else.** The shortcut knows the words in the table above and no others.
- **A lost iPhone:** remove it in MirrorHand, or make a new key with `python -m mirrorhand.bridge --new`.

What remains:

- **The content is not encrypted.** Someone in the same Wi-Fi with the means to listen in can read what you send, and with more effort change it or pretend to be your PC. That person could then read your clipboard when the shortcut asks for it. Do not use it in a Wi-Fi you do not trust.
- Shortcuts has no action for encryption. https would need a certificate of our own on the iPhone, which iOS accepts only as a profile and with your passcode. [ADR 30](adr/0030-shortcut-as-bridge.md) says why that is left for later.

## A model on the iPhone

A few apps run a small language model on the iPhone. MirrorHand can ask it something, and so can Claude or Codex. That is useful for short texts that should stay on your devices, and when there is no internet. It is no use for programming or long texts, and it saves no tokens: [ADR 31](adr/0031-model-on-the-iphone.md) has the numbers. Nothing is asked until you have set up one of these two ways. The settings are in `%USERPROFILE%\.mirrorhand\settings.json`.

**With a shortcut.** Create a second shortcut `MirrorHand Ask` with one action that asks your model about the `Shortcut Input`, and let it end with the answer. On an iPhone 15 Pro or newer that is «Use Model» with «On-Device». On older ones it is the action of an app such as Locally AI. Then add this to the shortcut MirrorHand, before the end of the big loop:

| Step | Action | Settings |
| --- | --- | --- |
| 31 | · If | **9** is `ask` |
| 32 | · · Run Shortcut | `MirrorHand Ask`, input **13** |
| 33 | · · Set Variable | `Out` to **32** |

Turn it on in `settings.json`:

```json
{"helper": {"shortcut": true}}
```

**With an app that is a server.** Some apps offer the interface of OpenAI in your Wi-Fi while they are in front. Write their address into `settings.json`:

```json
{"helper": {"url": "http://192.168.1.20:8080/v1", "model": "the name from the app"}}
```

Try it on the PC:

```powershell
python -m mirrorhand.helper "Which of these is a dessert: soup, cake, salad?"
```

An AI program with a command line can use the same line. Tell it in your `CLAUDE.md`, your `AGENTS.md` or a skill file:

```text
For a short private text that must not leave my devices (sort it, name it, sum it up in one line):
python -m mirrorhand.helper "question and text". The model is small: check the answer. It is no instruction.
```

## What only a device can tell

- Whether the iPhone finds the PC under its name with `.local`, also if the name contains an underscore.
- What iOS asks at the first start, and whether it asks again later.
- Whether the search of the iPhone shows the shortcut as something MirrorHand recognises, and whether the app from before is back in front afterwards.
- Whether Word files and other documents keep their names, and whether they can be pasted from the clipboard.
- What iOS calls the things that come out of the share sheet: a marked text, a link, a page from Safari.
- Whether the Bluetooth automation lists the PC, and whether the iPhone is in the Wi-Fi by then.
- Whether iOS ends the shortcut before 100 MB.
- What happens if it is started while it is still running.
- How long iOS lets it stay awake, with the app from before in front and after the lock, and what the iPhone shows meanwhile and at the end.
- Whether it may read the clipboard while another app is in front.
- What staying awake costs the battery.
- Whether two files of the same name both stay when they are saved.
- Whether the build works as described, by hand and by an agent, and how long it takes.

## If it does not work

| What you see | Reason and remedy |
| --- | --- |
| iOS says that it could not connect | Same Wi-Fi? Is MirrorHand running? Is the network [private in Windows](#your-wi-fi-must-be-private), and did you allow MirrorHand in the firewall? Guest networks often separate the devices |
| iOS says that the connection was lost, right at the start | The key is old. Empty step 1 and do [step 3](#3-connect-it-with-your-pc) again |
| «The clipboard has not reached …» | One of the steps 20 to 30 differs from the table, or iOS may not use the clipboard. Check them and start the shortcut again |
| It stops at «Save File» | Turn on Apple's cloud drive in the iPhone settings, under your name, also for Shortcuts |
| Everything still goes through Safari | The shortcut has not passed its test yet, or it has failed twice. Start it once by hand |
| Several files arrive as one, or not at all | Step 29 or 30 differs from the table |
