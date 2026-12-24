# The iPhone as a screen of the PC

`mirrorhand/extend.py` turns the direction around: an iPhone or iPad shows a part of the Windows desktop, and its fingers work there. Nothing is installed on the iPhone, and no driver on the PC.

**Not yet tried on an iPhone.** Tested so far: the server, the page and the sender in Microsoft Edge without a window, and real touches in a window of the test. [What only a device can tell](#what-only-a-device-can-tell) lists the open points.

## What it shows

| Source | What it is good for |
| --- | --- |
| a window (`window:<number>`) | More room without a driver. The window takes the shape of the iPhone, may lie behind others on the PC and gets its old place back at the end. One that the person could not resize either keeps its shape, and a minimised one is opened |
| the whole screen (`desktop`, `screen:<number>`) | Using the PC from the sofa. On an iPhone the text is small, so there is a magnifier |
| a screen that exists in software only (`extra`, `extra:<number>`) | A second desktop. It needs a driver that is installed already, see [Drivers](#drivers) |

The PC and the iPhone have to be in the same Wi-Fi, and the Windows firewall has to let MirrorHand accept connections. The PC needs Microsoft Edge, which is part of Windows 11.

## Functions

```python
extend = Extend(phone, changed)          # with phone(stop) as iphone: see exchange.py. changed(state): called on every change
extend.sources()                         # [{"id", "kind", "name", "width", "height"}, ...], windows from front to back
extend.start("desktop", stop=None)       # opens the page on the iPhone. Returns once it is there. stop: an event that ends the call
extend.start("desktop", by_hand=True)    # for a device that MirrorHand does not operate, such as an iPad. Returns at once
extend.allow(control=False)              # the person at the PC says yes to this device
extend.control(True)                     # its fingers reach the PC from now on, or no longer
extend.start("window:1234")              # while it runs: another source, without opening the page again
extend.stop()                            # ends the picture at once, closes the page and returns to the app from before
extend.remembers()                       # whether a device may come back without the question
extend.forget()                          # stops, and every device has to be confirmed again
extend.stop(quick=True)                  # without the way back, for when MirrorHand itself ends. Takes 3 s at most
extend.state()
```

`start` and `stop` take seconds, so an app calls them outside the thread that draws its window. `stop` ends the picture within its first milliseconds and then takes its time for the way back.

`state()` is a dictionary:

| Name | Content |
| --- | --- |
| `step` | see the next table |
| `source` | `id`, `kind` and `name`, or nothing |
| `control` | whether the fingers reach the PC |
| `viewer` | network address of the device |
| `key` | the keys that end it from anywhere on the PC, `Ctrl+Alt+Esc`. Empty if another program has them |
| `problem` | why it has ended. Empty if somebody ended it |
| `address`, `code` | only after `start(by_hand=True)`, and only until a device is there: the address to open, and its QR code as 37 lines of 37 characters. «1» is a dark square. A camera needs 4 light squares around them |

| `step` | Meaning | What the app shows |
| --- | --- | --- |
| `off` | nothing runs, no port is open | the button «PC on the iPhone» |
| `opening` | MirrorHand opens the page, or waits up to 10 minutes for the person to do it | a wheel, or the QR code with «Point the camera of your iPad at this, or open «PC Screen» there» |
| `asks` | a device waits that the PC does not know yet | the question «Show the screen of this PC on the iPhone?» with «Only watch», «Use it too» and «No». «No» is `stop()` |
| `connecting` | the page is there, the picture is not | a wheel |
| `live` | the iPhone shows the picture | what is shown, a switch for the fingers, the button «iPhone on the PC» |
| `lost` | no sign of life for 3.5 s: Wi-Fi gone, or another app in front on the iPhone | «Connection interrupted». After 10 minutes it ends |

## The way there and back

1. MirrorHand remembers the screen of the iPhone, starts Edge without a window and a web server for this one session.
2. It opens the page. The first time that is a new Safari tab. If the person has put the page on the Home Screen, MirrorHand opens it from there. On an iPad the person points the camera at the QR code.
3. The page proves that it knows the key. A new device waits until the person at the PC says yes. A device from the Home Screen is known already.
4. The page and Edge connect. The picture goes to the iPhone and the fingers come back over the same encrypted connection.
5. `stop`, the button on the page or Ctrl+Alt+Esc end it. MirrorHand closes the tab if the page is in front, and returns to the app from before. It leaves a page alone that the person has opened.

**Keep every AI away from the iPhone in the meantime** (`pause` at the control port). Its touches would reach this PC, even the button that approves its own question, and it would see the desktop. If the person lets the AI go on, turn the fingers off with `control(False)`.

AirPlay keeps running in the meantime, because MirrorHand needs its picture for the way back. The app should hide its picture of the iPhone while `step` is `live`: it would show the PC inside the PC.

### Without the bars of Safari

Safari on the iPhone keeps its address bar. Only a page on the Home Screen gets the whole screen. The page has a button for that. It moves to an address that stays the same and explains the three taps. Its name there is «PC Screen», because the [shortcut](SHORTCUT.md) is called «MirrorHand» already and both are opened by their names. From the next time on MirrorHand opens it from there, and falls back to Safari if that fails. The iPad has a full screen button instead.

## Fingers, pencil and keys

- Each finger becomes a finger on Windows, up to 10. So scrolling, zooming, dragging and the right click by holding work as on a PC with a touch screen.
- The Apple Pencil on an iPad becomes a pen with pressure and tilt.
- The magnifier enlarges the picture up to 6 times and moves it, without the PC noticing. While the device only watches, one finger moves the picture and two enlarge it.
- With a window as the source, fingers and keys reach only that window, its menus and its dialogs. If another window covers it, MirrorHand brings it to the front.
- Text goes to Windows character by character, so every script and emoji works. A real keyboard on the iPad also sends arrows, Esc, Tab, F1 to F12 and Ctrl or Cmd with a letter or digit. Alt+Tab and Ctrl+Esc do on the PC what they always do, also with a window as the source.
- While MirrorHand is connected as a Bluetooth keyboard, iOS does not show its own keyboard.
- A trackpad or mouse on the iPad clicks and drags like a finger. Its wheel does nothing.

### No click that nobody made

Windows clicks wherever a finger is lifted, also if the program that sends it calls it cancelled. Without news it lifts a finger by itself after 0.5 s, and clicks. So MirrorHand takes a finger back instead, which ends without a click, when

- iOS cancels it, for example for a call or a swipe to the Home Screen,
- the page is no longer in front, or the connection ends,
- the fingers are turned off, the source changes, the iPhone is turned, or the person presses the magnifier,
- there has been no news of it for 0.7 s,
- putting it down or lifting it arrives more than 0.25 s later than usual. After a break in the Wi-Fi several taps would arrive at once, and a late lift would turn a click into a right click,
- Windows refuses it.

It counts again once it was lifted. Measured with real touches in a window of the test: Windows makes a right click of a finger that stays for 0.5 to 0.6 s, and of the pencil after 0.3 to 0.35 s.

## Security

The picture may contain anything on the desktop, and the fingers can do anything the person can. So:

- **Only while it is on.** The server and Edge start with `start` and end with `stop`.
- **A key that never crosses the network.** It stands behind the `#` of the address, and MirrorHand types it over Bluetooth. The page proves with it that the offer to connect is its own, and the PC proves its answer (HMAC-SHA256). The proof covers the fingerprints of the encryption. Somebody who listens in the Wi-Fi can neither watch nor touch, nor stand in between.
- **Each proof is good for one attempt.** Repeating a recorded one gives nothing.
- **One device.** Once a device has shown the key, the server drops connections from every other address.
- **The person confirms every new device** at the PC, once. After 2 minutes without an answer it ends.
- **Fingers are off** until the person turns them on, in every session.
- **Ctrl+Alt+Esc ends it** from every program.
- **The limits of Windows.** The lock screen, the question for administrator rights and programs with more rights than MirrorHand get no input. Windows shows the first two on a desktop of their own, which ordinary programs cannot record either.
- **Edge** runs with a profile of its own that is deleted afterwards, without extensions, without internet and controlled through two pipes instead of a port.
- **The address on the Home Screen** contains a key that stays the same. Only a confirmed device gets it, over the encrypted connection. It lies in `extend.json` in the folder with the settings. All confirmed devices have the same one. `forget()` makes it worthless, for example if an iPad is lost or sold: then every device has to be confirmed again.

What remains:

- **The page itself comes over http.** Somebody who can change the traffic in the Wi-Fi, not only read it, could change the page before Safari shows it, and with it learn the key. Do not use this in a Wi-Fi you do not trust.
- While MirrorHand types into the address field, Safari may send the text to the search engine for suggestions. The key is worthless after the session. With the QR code nothing is typed.
- Edge finds a window by its title and takes the first one from the front, so MirrorHand first brings the right one there. If Edge has chosen another one all the same, MirrorHand notices that and ends with `SOURCE_GONE`, before a picture has left the PC.
- A program can forbid that its window is recorded. Then its place in the picture is black.
- Menus and dialogs of a program are often windows of their own. Whether they are in the picture if only the main window is the source has not been tried. The whole screen shows them.
- If Windows restarts for an update while the extra screen is on, it may start this Edge again, without a window. That happened once in the tests. It records nothing, because it only begins when MirrorHand says so, and it ends when the person signs out.

## Delay

Measured on 2026-12-23 with a second Edge on the same PC in place of the iPhone. The source was a covered window of 1202 × 838 points that showed the time and changed 64 times per second. Each row is one run of 8 s.

| Load of the PC | Priority of Edge | Pictures per second | Delay, median | 95 % within |
| --- | --- | --- | --- | --- |
| 45 % | above normal, as built | 32 | 78 ms | 94 ms |
| 55 % | above normal, as built | 32 | 80 ms | 94 ms |
| 62 % | normal | 31 | 81 ms | 102 ms |
| 99 % | above normal, as built | 19 | 108 ms | 279 ms |
| 98 % | normal | 17 | 91 ms | 397 ms |

- In an earlier run at 100 % load, with one Edge as sender and receiver, the higher priority gave 10 pictures per second instead of 3.
- A message from the page to the PC and back took 1 to 2 ms, so a finger waits for the Wi-Fi only.
- The Wi-Fi and the iPhone itself come on top. Neither they nor a whole screen are measured.
- Edge as sender needed 306 to 346 MB of memory at most, and 20 to 35 % of one processor core.

## Drivers

Windows can only get another screen from a driver. MirrorHand brings none and installs none. If one is there, its screens appear in `sources()` with the kind `extra`.

The best candidate is the [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver): MIT license, signed, any resolution. It needs administrator rights once. Its issue list has reports of a black main screen after an update. It has not been tried with MirrorHand.

## What only a device can tell

- Whether the picture starts without a tap, and the delay over the Wi-Fi.
- Whether the camera opens the QR code with the part behind the `#`. Two other programs have read these codes.
- Whether Safari accepts the wish to show each picture at once (`playout-delay`).
- Which bars of Safari stay in landscape, and how the page looks from the Home Screen.
- Whether the Home Screen keeps the part of the address behind the `#`, whether iOS finds the PC by its name, and whether the search finds «PC Screen».
- Whether the iPhone stays awake while the picture does not change.
- Whether AirPlay and this picture run together without heat or fewer pictures.
- Whether touches at the edges reach the page or start gestures of iOS.
- The pencil on an iPad.

Not tried either: several monitors, screens with a driver, and Windows on ARM.

## If it does not work

| Message | Reason and remedy |
| --- | --- |
| `PAGE_NOT_OPENED`, `NO_NETWORK` | the same as for files, see [SHARING.md](SHARING.md#if-it-does-not-work) |
| `SOURCE_GONE` | The window was closed, has just changed its title or was covered by another one with the same title, or the screen was unplugged. Choose again |
| `CAST_FAILED` | Edge is missing, did not start or may not record, or the title of the window has no letter from A to Z. The message says which |
| `EXTEND_OFF` | `allow` or `control` while nothing runs. Start it first |
| The page says «Connection interrupted» again and again | Does a guest network separate the devices? Is a VPN on? |
