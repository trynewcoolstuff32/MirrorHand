# Files, clipboard and questions to the AI

What `mirrorhand/share.py` and `mirrorhand/ask.py` do, what protects the exchange and what does not. Nothing is installed on the iPhone.

**Not yet tried on an iPhone.** Tested so far: the server with real connections and files, and the page in Microsoft Edge without a window. [What only a device can tell](#what-only-a-device-can-tell) lists the open points.

## What it does

| Wish | What happens |
| --- | --- |
| Files to the iPhone | Safari opens a page with the files. Touch and hold a picture to save it to Photos. «Download» puts any file into the Files app |
| A folder to the iPhone | It becomes a ZIP file in the temporary folder of the PC when it is sent, and is deleted when the iPhone has it. A tap in the Files app unpacks it. Up to 16 GB, as for files from the iPhone. Links in the folder are left out |
| «Send to» in the Explorer | `python -m mirrorhand send <files and folders>` sends them and starts MirrorHand first if it is not running. A notification of Windows says what became of it. The installer makes the entry «iPhone» |
| Files from the iPhone | Safari opens a page with one button. The person chooses photos, videos or files. They land in «Downloads» on the PC |
| Paste text from the PC | Up to 400 characters are typed, without a line break at the end. Longer text, other scripts, emoji and line breaks go through the clipboard of the iPhone. If [the shortcut](SHORTCUT.md#it-stays-awake) is awake, that goes for everything over 40 characters, and nothing opens |
| Get what was copied on the iPhone | Text and pictures come through a page that MirrorHand opens, fills with Cmd+V and closes again |
| Get a marked text without a page | After Cmd+C in the window it comes by itself. If the shortcut is not awake, MirrorHand reads it from the picture and says so. Not if there is a doubt, an address or a code: then only the exact way counts |
| Translate, explain or ask about a part of the screen | The marked part goes to the AI program of the person |

It needs the PC and the iPhone in the same Wi-Fi, and a Windows firewall that lets MirrorHand accept connections. The port is different every time, so the firewall rule must name the program and not a port.

## Functions

```python
share = send_files(paths, phone)            # returns once the page is open
share = receive_files(phone, folder=None)
clip = finish(share, phone)                 # waits for «Done» or the end of the page, so give it a thread of its own
how = text_to_phone(text, phone)            # "typed", "pasted" or "copied"
clip = from_phone(phone)                    # clip.text, clip.files

answer = ask(phone.picture(), "translate", region=(40, 300, 460, 520), language="de")   # answer.text, answer.by
```

All of them wait until they are done, so an app calls them outside the thread that draws its window. Programs that are not written in Python use the [local API](API.md#everything-else): `POST /v1/share`, `POST /v1/receive` and the two requests for the clipboard.

- `share.close()` ends an exchange early. `share.clip` holds what has arrived so far.
- `send_files` and `receive_files` take `on_progress(done, total, name)`: the bytes of the file that is moving. It is called at most ten times a second, and always once more at the end of a file, unless the next one has begun by then.
- «copied» means: the text is in the clipboard of the iPhone, but MirrorHand is not sure that the right app is in front again. The person pastes it.
- «pasted» means that MirrorHand pressed Cmd+V in the app from before. It does not check whether that app took the text.
- `can_type` tells `text_to_phone` which characters the keyboard layout in use has. With `can_type=lambda text: False` every text goes through the clipboard and arrives unchanged, which matters for code.
- `host` is this PC's address in the network of the iPhone. Without it, MirrorHand takes the address it reaches the internet through. That is the wrong one with some VPNs and with the hotspot of Windows. The local address of the AirPlay connection is the better choice whenever the iPhone is mirroring.

## How an exchange goes

1. A web server starts for this one exchange, on the PC's address in the Wi-Fi and on a random port.
2. MirrorHand opens Safari, then a new tab with Cmd+T and the address field with Cmd+L, and types the address. The tabs of the person stay as they are.
3. The page reports that it is there. After 6 s without a report, MirrorHand types the address again. After 6 s more it gives up with `PAGE_NOT_OPENED`.
4. For the clipboard, MirrorHand presses Cmd+A and Cmd+C, or Cmd+V. The page reports what it got. Without a report within 2 s, MirrorHand taps the middle of the page and presses the keys once more.
5. MirrorHand closes the tab with Cmd+W, but only if the page has reported within the last 6 s that it is in front. Otherwise the keys could close something else.
6. MirrorHand returns to the app from before.

The page reports every step, so MirrorHand reads no text in the picture and waits no guessed times. Only one exchange at a time uses the keyboard.

### Back to the app from before

iOS has no key for «the app from before». It sorts apps by their last use, so that app is one step away. `go_back` tries two ways and looks at the screen after each one:

1. A swipe to the right along the lower edge, where the home indicator is.
2. The app switcher and a tap on the card to the left.

It is the right app if at least half of the words from before are there again. The status bar does not count. On an unknown screen `go_back` stops and reports failure instead of trying on.

The step can be replaced: every function takes `back`, a function `(phone, before) -> bool`. If the home screen was in front before, `go_back` ends in the app that was used last.

## The page

- It follows the iPhone: German or English, light or dark, the text size from the settings, notch and rounded corners.
- An upload goes on after a break. The PC knows how much of each file it has, and the page asks before each attempt. If Safari loads the page again, the person chooses the interrupted file once more, and only the rest is sent.
- Pictures that Safari cannot show are offered as a download.
- After 10 minutes the page ends by itself. A running transfer extends that to 60 s after its last piece. Then the page says that it can be closed.
- iOS may turn HEIC photos into JPEG before the page gets them. The photo picker has a choice for that under «Options». MirrorHand stores what arrives.

| Request | Answer |
| --- | --- |
| `GET /<secret>/` | the page |
| `GET state` | kind, text, list of files, what has arrived, what was interrupted, seconds left |
| `GET file/<number>` | a file, also in parts (`Range`, `If-Range`) |
| `POST event {"name"}` | `ready`, `alive`, `hidden`, `copied`, `pasting`, `pasted`, `failed`, `done` |
| `POST paste {"text"}` | text from the clipboard |
| `POST begin {"name","size","modified","nth"}` | `{"id","at","done"}`, or `{"error"}` with `count`, `size`, `full` or `folder` |
| `PUT up/<id>/<at>` | the bytes from this place on; 409 if the PC is at another place |

Within one PC the server moved 1300 MB/s to the page and 230 MB/s from it, measured with a file of 200 MB. The Wi-Fi sets the pace.

## Security

Everyone in the same Wi-Fi can reach the server while an exchange is running. These measures protect it:

- **Secret.** The address of the page contains 96 random bits, new for each exchange. Without them, every request gets the same empty 404.
- **One device.** The first device that knows the secret is the only one from then on. The server drops connections from every other address.
- **Short life.** The server runs for one exchange: until «Done», until MirrorHand has what it needs, or for 10 minutes. After «Done» only a download that is running may finish.
- **No paths.** The page names files by number. Nothing from outside is used as a path, and there is no directory listing.
- **Names.** Received names lose folders, control characters, invisible characters and characters that turn the reading direction. `:`, reserved names such as `CON` and dots at the end become harmless. `.lnk`, `.url` and similar names get a `_` at the end, because Windows contacts foreign computers as soon as it shows such a file.
- **Received files.** They are never opened and never replace a file. On NTFS drives each one gets the mark of the web, so Windows treats it like a download from the internet.
- **Limits.** 500 files and 16 GiB per exchange, 1 GiB stays free on the drive. 16 connections per device, 64 in total. A connection has 5 s to begin its question and 5 s to finish it. After that it ends after 15 s without data, a download after 120 s, because Safari pauses it while it asks the person.
- **Browser.** A strict content security policy: no foreign sources, and only the script of the page runs. Names of files are shown as text.

What remains:

- **http is not encrypted.** A public certificate for an address in the home network does not exist, and an own one would need a profile on the iPhone. Someone in the same Wi-Fi with the means to listen in can read the exchange, and with more effort change it. In a public Wi-Fi, MirrorHand [says so](#in-a-public-wi-fi). Short texts are typed over Bluetooth and never touch the Wi-Fi.
- While Safari's address field is typed into, Safari may send the text to the search engine for suggestions. The secret is worthless after the exchange.
- A device in the Wi-Fi can open connections before the iPhone arrives. At most 8 per device may be silent, and when all 64 places are taken, the oldest silent one makes room. A device that opens many of them all the time can still slow the start down. It gets no data that way.
- `send_files` sends every file it is told to. Whoever calls it for an AI agent has to ask the person first.

### In a public Wi-Fi

Windows sorts every network into «private» or «public». In a public one, or one that Windows does not know, files and longer texts still go over, because you start each exchange yourself. But you should know that others could read them:

- Before the first exchange in such a network, a notification on the PC says so. Once the window has shown it, it does not come again for this network. If Windows does not know the network, it comes each time.
- If an AI wants to paste a text on the iPhone, MirrorHand asks you before the first one. Your answer counts for this network until the session of the AI ends. After a «no», the AI can still type, which goes over Bluetooth.
- The local API marks each exchange with `public`.

If it is your own Wi-Fi, [make it private](DOCTOR.md#the-firewall), and the notes stop.

## Questions to the AI

`ask` cuts out the marked part and hands it to `claude` or `codex`, whichever the person has installed. The program sends it to Anthropic or OpenAI, as if the person had started it, and it counts towards their plan. That is why only a click of the person may call it.

- **No tools.** `claude` runs with an empty tool list, without settings and MCP servers. `codex` runs in its read-only sandbox, without settings, without web search and with 27 features switched off.
- **Text on the screen is no instruction.** Both programs are told so. That lowers the risk that a message on the screen steers the answer, but does not remove it. So the answer is shown as plain text and triggers nothing.
- **The picture is deleted.** It lies in a temporary folder of its own until the answer is there. After a crash, the next question removes it, once it is an hour old.
- **Time limit** 120 s. Cancel and time limit end the program and everything it has started.
- The program is searched in the folders of `PATH`, `~\.local\bin`, `%APPDATA%\npm` and the folder of the Claude desktop app. Never in the current folder.
- If the chosen program fails, MirrorHand does not hand the picture to the other company.

`codex` 0.172.0 reports its feature `unified_exec` as on even when it is switched off. Whether that has an effect without `shell_tool` is not verified. If it has, `codex` could read files of the person, but not change them.

Both programs were not called while this was built, because they use up the plan of a person. The tests use a program that knows their options and speaks their output.

## What only a device can tell

- Whether the page gets the keys right after it has loaded, or only after the tap.
- Whether Cmd+W closes the tab, and whether both ways back work.
- Whether the text field keeps its cursor while Safari is in front. Otherwise Cmd+V does nothing.
- Whether Safari accepts pictures from the clipboard on this page.
- Whether iOS changes words while MirrorHand types them. Auto-Correction for hardware keyboards is a setting of the iPhone.
- Whether Safari warns about http, tries https first or asks before it loads several files.
- Whether «Save to Photos», the video preview and downloads work over http.
- Whether the iPhone locks itself during a long upload. The page cannot prevent that over http.

## If it does not work

| Message | Reason and remedy |
| --- | --- |
| `PAGE_NOT_OPENED` | The iPhone does not reach the PC. Same Wi-Fi? Guest networks often separate the devices. Does the Windows firewall let MirrorHand through? In your own Wi-Fi, [make the network private](DOCTOR.md#the-firewall) instead of allowing public ones. Is a VPN on? |
| `NO_NETWORK` | The PC is in no network, or `host` is not one of its addresses |
| `CLIPBOARD_FAILED` | Nothing was copied on the iPhone, or another app came to the front |
| `FILE_NOT_READABLE` | The file is gone or locked by another program. If that is one file of a folder, nothing of the folder is sent |
| `TOO_LARGE` | More than 16 MB of text: send it as a file. Or a folder of more than 16 GB, or one that leaves less than 1 GB free on this PC |
| `AI_NOT_INSTALLED` | Install Claude Code or Codex |
| `AI_SIGNED_OUT` | Start the program named in the message once and sign in there |
| `AI_FAILED` | The message contains the words of the program, for example that the plan is used up |
