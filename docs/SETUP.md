# Setup guide

This guide takes you from a fresh Windows PC to an AI that uses your iPhone. The longest part is waiting for downloads. Agents read [AGENTS.md](../AGENTS.md) first: it says which steps they may do and which need the person.

## What you need

| Item | Notes |
| --- | --- |
| Windows 11, 64-bit | Windows 10 from version 2004 on may work, but nobody has tested it |
| Bluetooth adapter | It has to work as a keyboard for the iPhone, which Windows calls the peripheral role. [Step 3](#from-source) checks that |
| iPhone | Tested with an iPhone 14 Plus on iOS 26. No app, no jailbreak, no cable. On other models MirrorHand calculates how large things are from the width of the screen in points; nobody has measured that yet. Not known: where the search field stands on models with a Home button (SE), and what Settings > Display & Brightness > Display Zoom changes |
| PC and iPhone in the same Wi-Fi | The network must let devices reach each other. Many hotels, trains, libraries and guest networks do not |
| An AI program, if you want one | Claude Code, Codex, Claude Desktop and others, see [CLIENTS.md](CLIENTS.md) |

## 1. Install

<!-- release:start
### With the installer

1. Download `MirrorHand-Setup-<version>.exe` from the [latest release](https://github.com/trynewcoolstuff32/MirrorHand/releases/latest), about 40 MB. It brings everything along, also Python and the AirPlay receiver.
2. Open the file. It has no code signing certificate, so Windows does not know who made it:
   - Edge and Chrome may hold the download back. Choose «Keep».
   - Windows may show «Windows protected your PC». Click «More info», then «Run anyway».
   - Smart App Control blocks the file. There is no way around it except switching it off, and we advise against that for one program. Use the way from source instead.
3. The installer shows one page with two check marks: start with Windows, and let the iPhone through the firewall. It works without administrator rights. Only for the firewall, Windows asks for them, and you can say no.
4. MirrorHand starts. Go on with [the settings on the iPhone](#2-settings-on-the-iphone).

MirrorHand is in `%LOCALAPPDATA%\Programs\MirrorHand` and takes about 120 MB. [RELEASE.md](RELEASE.md#what-windows-shows) says more about the warnings.

### From source
release:end -->

An installer will follow. Until then you run MirrorHand from its source. The commands are for PowerShell: open the Start menu, type `powershell` and press Enter.

<a name="from-source"></a>

1. Install three programs. Afterwards open a new PowerShell window, so that it finds them.

   ```powershell
   winget install Python.Python.3.13
   winget install Git.Git
   winget install MSYS2.MSYS2
   ```

   You can also get them from [python.org](https://www.python.org/downloads/windows/), [git-scm.com](https://git-scm.com/download/win) and [msys2.org](https://www.msys2.org). MSYS2 must be in `C:\msys64`, its usual place.
2. Get MirrorHand. Choose a folder inside your user profile, but not in OneDrive. In a folder directly on `C:`, other accounts of this PC could change the program.

   ```powershell
   cd $env:USERPROFILE
   git clone https://github.com/trynewcoolstuff32/MirrorHand
   cd MirrorHand
   py -3.13 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Check whether this PC can do it, before you build anything:

   ```powershell
   .\.venv\Scripts\python.exe -m mirrorhand.doctor --hardware
   ```

4. Build the AirPlay receiver [UxPlay](https://github.com/FDH2/UxPlay). This loads about 430 MB of packages and takes 5 to 15 minutes. The result is in `uxplay\bin` and `uxplay\lib`.

   ```powershell
   .\build.cmd
   ```

### The MirrorHand window

It shows the iPhone on your desktop and is a program of its own, written in Rust. You can do without it: the commands in PowerShell, VS Code and the AI programs work the same. [Build it](../app/README.md#build), start MirrorHand with `.\start.cmd`, and then, in a second PowerShell window:

```powershell
cd $env:USERPROFILE\MirrorHand
.\app\target\release\mirrorhand.exe
```

[Operate the iPhone](../app/README.md#operate-the-iphone) lists what mouse, touchpad and keys do. It has been tested with a simulated iPhone, and not yet with a real one.

## 2. Settings on the iPhone

These settings work on our test iPhone, an iPhone 14 Plus with iOS 26. Check the first three before the iPhone connects for the first time.

| Setting | English path | German path | State | Why | What you notice if it is wrong |
| --- | --- | --- | --- | --- | --- |
| Zoom | Settings > Accessibility > Zoom | Einstellungen > Bedienungshilfen > Zoom | **on** | only then does iOS accept a Bluetooth touch screen | you see the picture and can type, but touches do nothing |
| AssistiveTouch | Settings > Accessibility > Touch > AssistiveTouch | Einstellungen > Bedienungshilfen > Tippen > AssistiveTouch | **off** | otherwise iOS loses Cmd, Option and Shift of the keyboard | the search does not open, and capital letters, shortcuts and brightness do not work |
| Full Keyboard Access | Settings > Accessibility > Keyboards & Typing > Full Keyboard Access | Einstellungen > Bedienungshilfen > Tastaturen & Texteingabe > Tastatursteuerung | **off** | while it is on, no key of MirrorHand arrives | no text and no search, and the iPhone shows its own keyboard when you tap a text field |
| Keyboard layout | Settings > General > Keyboard > Hardware Keyboard | Einstellungen > Allgemein > Tastatur > Hardwaretastatur | **the same** as in the studio under Devices | the PC sends keys, and the iPhone makes characters of them | wrong characters, for example `y` and `z` have changed places |
| Portrait Orientation Lock, if you like | Control Center | Kontrollzentrum > Ausrichtungssperre | **off** for the [wide layout](#wide-layout), otherwise on | on an upright picture an AI always knows where to touch | on: nothing turns. Off: the picture turns with the iPhone, an AI first has to find out which way it lies, and gets `LANDSCAPE` if nothing shows that |

- **Zoom:** if the screen gets larger, double-tap it with three fingers.
- **Zoom and AssistiveTouch:** if you change one of them later, turn Bluetooth on the iPhone off and on again.
- **Full Keyboard Access:** when you turn it off, iOS asks whether you are sure. Tap Yes. Typing works again at once.
- **Keyboard layout:** its menu is only there while the keyboard is connected, so it follows in [part 3](#3-connect).

Also recommended: Settings > Notifications > Screen Sharing > Allow Notifications: off. Private messages then do not show up in the picture, and an AI does not read them. Written from memory, not checked on a device.

## 3. Connect

There are two connections, and each works without the other:

| Connection | What it is for | What you see if only this one is there |
| --- | --- | --- |
| Bluetooth | touches and keys | the iPhone says «Connected», but the PC shows no picture |
| Wi-Fi, with Screen Mirroring | the picture | the PC shows the iPhone, but touches do nothing |

Bluetooth comes back by itself. The mirroring you start again after each break. Or you turn on «Connect Automatically» in the settings of the studio: then it is meant to come back by itself after a short break, and after a long one with one click on the PC. The click has been tried on an iPhone, the return without one not yet. Apple's Bonjour is not needed: the receiver announces itself in the network.

1. **Tell Windows that the Wi-Fi is your own.** Open Windows Settings > Network & internet > Properties and choose Private network under Network profile type. Otherwise the firewall keeps the iPhone out. Do this only at home, never in a café, a hotel or a school.
2. **Close the Settings app of Windows.** While it is open, the iPhone may connect to the PC the wrong way, like headphones.
3. **Start MirrorHand.** It runs until you close this PowerShell window.

   ```powershell
   .\start.cmd
   ```

   It writes one line for each event, with date and time. After some seconds, a line ends with `this PC is visible as a keyboard`: now you can pair. When the picture arrives, a line says `picture` and its size. If it says that MirrorHand is already running or its port is taken, type `.\start.cmd status`. If that answers, MirrorHand runs in another window or in the background, and you can go on.

   If the firewall of Windows asks about UxPlay, allow **private networks** only. Do not press Cancel: Windows would then make a rule that keeps the iPhone out.

   <!-- release:start
   With the installer, you find MirrorHand in the Start menu. The MirrorHand window shows the PIN and leads to the studio, so you need none of the commands below.
   release:end -->
4. **Pair over Bluetooth.** On the iPhone, open Settings > Bluetooth and tap the name of the PC under Other Devices. Confirm on both sides. If the name is there twice, pair both. Later the iPhone connects by itself.
5. **Choose the keyboard layout.** On the iPhone, open Settings > General > Keyboard > Hardware Keyboard. This menu is only there while the keyboard is connected. MirrorHand starts with the layout of Windows. To change that, open a second PowerShell window, then the page Devices, and choose the layout of the iPhone. If the two differ, wrong characters arrive.

   ```powershell
   cd $env:USERPROFILE\MirrorHand
   .\start.cmd studio
   ```

6. **Mirror the screen.** On the iPhone, open Control Center > Screen Mirroring > MirrorHand. It asks for a PIN once. This command in the second PowerShell window shows it, and so does the MirrorHand window if you have built it:

   ```powershell
   .\start.cmd status
   ```

7. **Try it**, also in the second window. The first command prints the screen as text, the second one goes to the home screen:

   ```powershell
   .\start.cmd look
   .\start.cmd act home
   ```

## 4. Connect your AI

Run `.\start.cmd studio` in the folder of MirrorHand, open AI Programs and press Connect next to your program. Then start that program again:

- Claude Code: a new session is enough.
- Claude Desktop: closing its window is not enough. Click its icon next to the clock with the right mouse button, choose Quit, and open it again.

Or do it by hand. Put the folder of your MirrorHand into these lines:

```powershell
claude mcp add --scope user mirrorhand -- "C:\path\to\MirrorHand\.venv\Scripts\python.exe" "C:\path\to\MirrorHand\mcp_server.py"
codex mcp add mirrorhand -- "C:\path\to\MirrorHand\.venv\Scripts\python.exe" "C:\path\to\MirrorHand\mcp_server.py"
```

For Codex, add the last two lines of this entry in `%USERPROFILE%\.codex\config.toml`:

```toml
[mcp_servers.mirrorhand]
command = 'C:\path\to\MirrorHand\.venv\Scripts\python.exe'
args = ['C:\path\to\MirrorHand\mcp_server.py']
tool_timeout_sec = 180
default_tools_approval_mode = "writes"
```

- `tool_timeout_sec`: Codex gives up a call after 60 seconds. MirrorHand begins no new step after 50, but it finishes the one that is running, and a question to you can take 45 more. So allow 180.
- `default_tools_approval_mode`: with `writes`, Codex asks you before each `act`, but not before `look` and `zoom`. This needs Codex 0.144.0 or newer. If you run Codex with full access, it does not ask at all.

Every other program that starts MCP servers over stdio takes the same command. The ChatGPT website cannot use MirrorHand, because it only reaches servers on the internet.

In Claude Code and Codex, `/mcp` shows whether it has worked. Then ask for something harmless: «Open the Calculator on my iPhone and compute 12 times 34.»

**Keep the MirrorHand window or the studio open while an AI works.** The first page of the studio shows each step, has the button Pause and asks you before the AI sends, pays or deletes something. If nobody answers within 45 seconds, the step does not happen. The page Approvals & Privacy says what MirrorHand asks about.

If MirrorHand is not running, the AI program starts it in the background.

## 5. More, if you want it

- **VS Code:** the iPhone in the side bar, and the button to test your website. See [its guide](../vscode/README.md#install).
- **Skills**, called Automations in the studio: flows that run without an AI. Not yet tried on an iPhone. See [SKILLS.md](SKILLS.md).
- **A shortcut on the iPhone** for files and the clipboard, so that they no longer go through Safari. Not yet tried on an iPhone. See [SHORTCUT.md](SHORTCUT.md#set-it-up).
- **The firewall for files and website tests**, both not yet tried on an iPhone: the iPhone opens a page of this PC. For that, Windows has to let Python through as well, and the Wi-Fi must be a private network. The doctor tells whether something is missing, see [The firewall](DOCTOR.md#the-firewall).
- **Notifications of the iPhone in the local API:** off by default. You turn them on in the studio. Calls come with them.
- **What the iPhone plays, and its battery, in the local API:** on by default, not yet tried on an iPhone. The studio turns off both under «Approvals & Privacy», with «Music and Battery». In the API that is the setting `media`, see [API.md](API.md#music).
- **Messages and contacts of the iPhone**, not yet tried on an iPhone: both are off by default. See the next section.

### Messages and contacts

MirrorHand can read and send SMS and iMessage over Bluetooth, and look up names and numbers.

1. In the studio, open Approvals & Privacy and turn on Messages, Contacts or both.
2. On the iPhone, open Settings > Bluetooth and tap (i) next to the name of the PC. Turn on Show Notifications for messages and Sync Contacts for contacts (German: Mitteilungen anzeigen, Kontakte synchronisieren).
3. If the [doctor](DOCTOR.md#phone-link) says that Phone Link holds the connection, click «Quit Phone Link».

If the two switches are missing, the PC is paired only as a keyboard. Remove it on the iPhone and pair it anew, on the iPhone and on the PC. This is written from what others have measured, and not yet tried.

To see each step, turn both off in MirrorHand and run `python -m mirrorhand.messages --check`. It takes less than 30 s, sends nothing and prints only numbers, codes and lengths. With `--unread` it also reads one unread message and says whether that marks it as read. What it needs is in [decision 41](adr/0041-messages-and-contacts.md#try-it-on-a-device).

## Wide layout

**Experimental, by hand for now.** iOS can turn an app into landscape while the iPhone stays as it lies. Some apps then show more side by side.

1. Turn Portrait Orientation Lock off in Control Center (German: Ausrichtungssperre).
2. Turn AssistiveTouch on, and Always Show Menu on the same page (Menü immer einblenden). A dot appears on the screen.
3. Open the app by its icon. Tap the dot, then Device > Rotate Screen > Left (Gerät > Bildschirm drehen > Links).
4. In the MirrorHand window, press F12 if clicks land in the wrong place.
5. To go back, tap the dot, then Device > Rotate Screen > Portrait (Hochformat). Turn AssistiveTouch off again.

What to expect:

- On the iPhone 14 Plus, Safari turned and the Settings app stayed upright. We have not tried other apps, nor «Right».
- We have measured where touches land after «Left», and F12 follows from that. The MirrorHand window itself has not been tried with it.
- An AI can do steps 3 and 5 with `rotate left` and `rotate upright`, once you have done steps 1 and 2. In landscape it first moves the dot a little and puts it back, to find out which way the iPhone lies. Without the dot, or if it is in the lowest quarter of the screen, it touches nothing and gets `LANDSCAPE`. Not yet tried on an iPhone, see [the decision](adr/0043-landscape.md).
- While AssistiveTouch is on, the search, capital letters and shortcuts may not work.
- The picture keeps the shape of the iPhone screen. As far as we know, only Apple's iPhone Mirroring on a Mac with macOS 27 can give an app another shape.
- Protected videos, for example from Netflix, stay black over AirPlay in every layout.

## Coming from version 1

The mouse has become a touch screen, so the iPhone needs other settings and a new pairing.

1. Close the two windows of version 1. Then get the new version:

   ```powershell
   git pull
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\build.cmd
   ```

2. On the iPhone, turn AssistiveTouch **off** and Zoom **on**, as described in [part 2](#2-settings-on-the-iphone).
3. Forget the old pairing, because iOS remembers the mouse:
   - Windows: Settings > Bluetooth & devices > Devices, Remove device for every entry of this iPhone. Then close Settings.
   - iPhone: Settings > Bluetooth, (i) next to the PC, Forget This Device.
4. Go on with [part 3](#3-connect). The iPhone asks for the PIN once more, because the receiver has a new identity.

Entries of AI programs that start `mcp_server.py` still work. Gone are the programs `hid_ctl.py` and `screen.py`, the error codes in German, and the steps of the mouse such as `goto`, `mode` and `calib`. [AGENTS.md](../AGENTS.md#steps) lists the steps of today.

## If something does not work

Start with the doctor. It checks everything from the Bluetooth adapter to the text recognition, names one problem at a time and says what to do. With `--fix` it repairs what a program can repair:

```powershell
.\.venv\Scripts\python.exe -m mirrorhand.doctor --fix
```

As long as MirrorHand runs, the studio shows the same under Diagnosis.

| What you see | What helps |
| --- | --- |
| The iPhone says «Connected», but nothing happens | The [pairing is stale](DOCTOR.md#a-stale-pairing), or it is only the one for headphones. Remove it on both sides, close the Windows settings and pair again |
| Keys arrive, touches do not | Turn Zoom on, then Bluetooth on the iPhone off and on |
| No text arrives, the search does not open, and the iPhone shows its own keyboard | Turn Full Keyboard Access off and tap Yes, see [the settings](#2-settings-on-the-iphone) |
| Capital letters, shortcuts and the search do not work | Turn AssistiveTouch off, then Bluetooth on the iPhone off and on |
| Other characters arrive than typed | Choose the same keyboard layout on the iPhone and in the studio under Devices |
| Characters arrive twice, taps become long presses | The PC is too busy. Close the program that the doctor names, see [Bluetooth is slow](DOCTOR.md#bluetooth-is-slow) |
| MirrorHand is not in the list of Screen Mirroring | See [below](#mirrorhand-is-not-in-the-list-of-screen-mirroring) |
| The mirroring stops by itself | See [The picture breaks off](DOCTOR.md#the-picture-breaks-off) |
| An app is black in the picture | iOS protects it, for example in banking and streaming apps. Nothing helps |
| Only a video is in the picture, `VIDEO_ONLY`, `LANDSCAPE` | Some apps, for example Reddit, take the PC for a television and send only their video. The MirrorHand window stays upright and shows it between black bars. Use the website of the app in Safari. If the iPhone lies on its side, hold it upright. If the [wide layout](#wide-layout) is on, go back to Portrait |
| `NO_OCR_LANGUAGE` | Windows has no text recognition for its language. Add German or English under Settings > Time & language > Language & region |
| «MirrorHand is already running, or its port is taken» | An AI program has started it in the background, or version 1 still runs. The doctor tells which |
| The AI program does not have the tools | Start it again. [CLIENTS.md](CLIENTS.md#if-it-does-not-work) has more |

The log is in `%USERPROFILE%\.mirrorhand\service.log`. Look through it before you send it to anybody.

### MirrorHand is not in the list of Screen Mirroring

- PC and iPhone must be in the same network, and it must let devices reach each other. Turn off VPNs on both.
- Windows must let UxPlay through its [firewall](DOCTOR.md#the-firewall), and treat your own Wi-Fi as private: Settings > Network & internet > Properties > Private network.
- Some Wi-Fi adapters by Intel swallow the search of the iPhone. In Device Manager, open Network adapters > your adapter > Advanced and turn off «Packet Coalescing».
- The mobile hotspot of Windows probably does not help. UxPlay offers itself only on adapters with a gateway, and the hotspot has none. We have read that in its source and not tried it. A hotspot from a second phone should work better, but nobody has tried that either.

## Update

```powershell
git pull
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If something in the folder `uxplay` has changed, run `.\build.cmd` too. Then start MirrorHand and your AI program again.

## Stop and remove

Press Ctrl+C in the PowerShell window where `start.cmd` runs, or close it.

If an AI program has started MirrorHand in the background, there is nothing to close. It runs until you sign out of Windows, or until you type this in the folder of MirrorHand:

```powershell
.\start.cmd stop
```

To remove MirrorHand:

<!-- release:start
If you have used the installer:

1. Open Windows Settings > Apps > Installed apps, find MirrorHand, and choose Uninstall. It ends MirrorHand, takes it out of the AI programs and the start with Windows, and deletes its folder.
2. Windows asks for administrator rights, because of the rules of the firewall. If you say no, the rules stay, and a message says where to delete them.
3. It asks whether your settings, the pairing and your skills should go too. If you say no, they stay in `%USERPROFILE%\.mirrorhand`.
4. Remove the iPhone in the Bluetooth settings of Windows, and forget the PC on the iPhone. Turn Zoom off again if you do not use it otherwise.

If you run it from its source:

release:end -->

1. In the studio, open AI Programs and press Disconnect for each one.
2. Stop MirrorHand. Remove the iPhone in the Bluetooth settings of Windows, and forget the PC on the iPhone.
3. Delete the folder of MirrorHand. Settings, skills and earlier sessions are in `%USERPROFILE%\.mirrorhand`; delete that folder too if you no longer need them.
4. If you allowed UxPlay or Python in the firewall: Windows Defender Firewall > Advanced settings > Inbound Rules, and delete the rules for the files in that folder.
5. Turn Zoom off again if you do not use it otherwise.
