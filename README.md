<div align="center">

<h1><picture><source media="(prefers-color-scheme: dark)" srcset="brand/logo-dark.svg"><img src="brand/logo.svg" width="292" alt="MirrorHand"></picture></h1>

Your iPhone on your Windows PC. Use it with mouse and keyboard,<br>or let Claude, Codex and other AI programs use it for you while you watch.

<a href="docs/SETUP.md">Setup</a> &nbsp;&nbsp; <a href="AGENTS.md">For AI agents</a> &nbsp;&nbsp; <a href="docs/PRIVACY.md">Privacy and approvals</a>

[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/trynewcoolstuff32/mirrorhand)

<img src="brand/readme.webp" width="860" alt="Drawing of a Windows desktop with an iPhone in the middle. Claude has written a message, and MirrorHand asks: Send this? The mouse pointer is on the button Send. A warm frame around the window shows that Claude is at work. A card at the lower right shows that the iPhone is connected.">

</div>

MirrorHand shows your real iPhone on a Windows PC, where you and AI programs can use it. Nothing is installed on the iPhone: no app, no cable, no jailbreak, no Mac. MirrorHand installs no drivers on the PC either.

Bluetooth carries touches and keys, the Wi-Fi carries the picture (AirPlay). An AI reads the screen as text, touches, types and checks the result. You can ask it, for example:

- «Open Notes on my iPhone and write a shopping list.»
- «Search in the Google app how tall the Eiffel Tower is and tell me the answer.»

It is free and source available. Tested on Windows 11 with one iPhone 14 Plus, iOS 26. The picture above is a drawing.

<p align="center"><img src="docs/demo.gif" width="270" alt="MirrorHand swipes to the next home screen page, opens the Google app, types a question and scrolls through the answer on a real iPhone"></p>

<p align="center">A scripted run on a real iPhone with version 1. Sped up about 1.5 times, waiting times shortened, private parts blurred. <a href="docs/demo.mp4">MP4</a></p>

## What it does

Where it says «not yet tried on an iPhone», a part is tested only on the PC, with invented screens and simulated phones.

**By hand**

- The [MirrorHand window](app/README.md#operate-the-iphone) shows the iPhone on your desktop: click to tap, drag to swipe, right-click for a long press, and type. As soon as you touch the iPhone there, the AI stops. For now you have to [build it separately](docs/SETUP.md#the-mirrorhand-window). In use on the iPhone 14 Plus since 23 December 2026.
- [VS Code](vscode/README.md) shows it in the side bar. Not yet tried on an iPhone, nor in a real VS Code window.
- In PowerShell, `.\start.cmd look`, `act` and `zoom` do the same as the tools of an AI.
- 32 [keyboard layouts](docs/adr/0026-keyboard-layouts.md), so that capital letters and symbols arrive as typed. Tried on the iPhone: Swiss German.

**With an AI**

- Three tools: `look` lists what is on the screen, `act` runs steps, `zoom` gives a picture.
- 32 kinds of steps such as `open Notes`, `tap "New Note"`, `set "Low Power Mode" on` or `expect Delivered`. One call can hold several, and each one waits for its target.
- One click connects Claude Code, Codex, Claude Desktop and 8 other [AI programs](docs/CLIENTS.md). **Codex works:** on 24 December 2026, Codex 0.172.0 used version 2 on a real iPhone. It opened the Calculator, typed the sums and read the results. Claude Code has used version 1 on a real iPhone and version 2 on the PC only. Claude Desktop and the 8 others have not been tried, their entries follow the documentation.

**Skills**, called Automations in the studio, not yet tried on an iPhone

- A [skill](docs/SKILLS.md) is a flow with a name, such as «read today's events». It runs without an AI, and stops instead of guessing.
- [27 skills](docs/SKILLS.md#skills-that-come-with-mirrorhand) come with MirrorHand. You add your own: do it once by hand, and MirrorHand records it.
- An AI starts a skill with one step. You start it in the studio, or [at a time of day](docs/SKILLS.md#let-it-run-by-itself) while the iPhone is mirrored.

**Files and clipboard**. On an iPhone, only texts were tried, with an earlier build: 6 of 6 arrived

- In both directions: drop files on the window, or press Ctrl+V there. They stay in your Wi-Fi and go through a [page in Safari](docs/SHARING.md) or a [shortcut](docs/SHORTCUT.md) that you set up once.

**Safety and approvals**, not yet tried on an iPhone

- Pause in the MirrorHand window, in the studio or in VS Code stops an AI in the middle of its step. It goes on only after you press Resume.
- MirrorHand asks you before an AI sends, posts, pays, deletes, calls or changes an account. For each kind you choose: ask, allow or never.
- Before an AI sees the screen, MirrorHand replaces phone numbers, e-mail addresses, card numbers and codes by [placeholders](docs/PRIVACY.md#masking).

**For developers**, not yet tried on an iPhone

- The [website test](docs/TESTING.md) checks the site of your development server in Safari on the iPhone, and an AI can work with its report.
- [Replays and bug reports](docs/REPORTS.md), and a [local API](docs/API.md) for your own scripts.

Settings, approvals, AI programs, skills and earlier sessions are in the studio. `.\start.cmd studio` opens it.

## Install

<!-- release:start
1. Download `MirrorHand-Setup-<version>.exe` from the [latest release](https://github.com/trynewcoolstuff32/MirrorHand/releases/latest). It has about 40 MB and brings along all that it needs.
2. Open it. The file has no code signing certificate, so Windows does not know it. In Edge or Chrome choose «Keep», in the blue window «More info» and then «Run anyway». If Smart App Control is on, it blocks the file. [What Windows shows](docs/RELEASE.md#what-windows-shows) has the details.
3. Choose whether MirrorHand starts with Windows and whether the iPhone may come through the firewall. The firewall is the one thing for which Windows asks for administrator rights. You can say no, but then the picture does not arrive.
4. Go on with [Set up the iPhone](#set-up-the-iphone).

To remove it, use the settings of Windows. Your settings and skills stay in `%USERPROFILE%\.mirrorhand` if you want that.

### From source
release:end -->

An installer will follow. Until then, MirrorHand runs from source. You need:

- Windows 11, 64-bit. Nobody has tested Windows 10.
- A Bluetooth adapter that can act as a keyboard. The line with `--hardware` below checks yours.
- PC and iPhone in the same Wi-Fi.
- [Python 3.13](https://www.python.org), [Git](https://git-scm.com) and [MSYS2](https://www.msys2.org) in `C:\msys64`.

Open PowerShell from the Start menu. The folder must not be in OneDrive.

```powershell
cd $env:USERPROFILE
git clone https://github.com/trynewcoolstuff32/MirrorHand
cd MirrorHand
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m mirrorhand.doctor --hardware
.\build.cmd
```

`build.cmd` builds the AirPlay receiver [UxPlay](https://github.com/FDH2/UxPlay) from its source. It loads about 430 MB in 5 to 15 minutes. [docs/SETUP.md](docs/SETUP.md) explains every step.

An agent that runs commands on your PC, such as Claude Code or Codex, can do most of this: tell it to read [AGENTS.md](AGENTS.md). A chat in the browser cannot.

## Set up the iPhone

Before you connect it, in Settings > Accessibility ([German names](docs/SETUP.md#2-settings-on-the-iphone)):

| Setting | Value | Why |
| --- | --- | --- |
| Zoom | **on** | only then does iOS accept a Bluetooth touch screen. If the screen gets larger, double-tap it with three fingers |
| Touch > AssistiveTouch | **off** | otherwise Cmd, Option and Shift of the keyboard get lost |
| Keyboards & Typing > Full Keyboard Access | **off** | otherwise no key arrives |

Then connect:

1. At home, tell Windows that the Wi-Fi is yours: Windows Settings > Network & internet > Properties > Network profile type > Private network. Never do that in a café, a hotel or a school.
2. Close the Settings app of Windows and run `.\start.cmd`. Leave this PowerShell window open. If the Windows firewall asks, allow private networks only.
3. On the iPhone, open Settings > Bluetooth, tap the name of the PC and confirm. If it is there twice, pair both.
4. Choose the same keyboard layout on both sides, otherwise wrong characters arrive. iPhone: Settings > General > Keyboard > Hardware Keyboard. MirrorHand starts with the layout of Windows. To change that, open a second PowerShell window and then the page Devices:

   ```powershell
   cd $env:USERPROFILE\MirrorHand
   .\start.cmd studio
   ```

5. Open Control Center > Screen Mirroring > MirrorHand. The iPhone asks once for a PIN. `.\start.cmd status` in the second window shows it.

If MirrorHand is not in that list, [this helps](docs/SETUP.md#mirrorhand-is-not-in-the-list-of-screen-mirroring). For everything else, the [doctor](docs/DOCTOR.md) names one problem at a time and repairs what a program can repair:

```powershell
.\.venv\Scripts\python.exe -m mirrorhand.doctor --fix
```

Coming from version 1? [Some settings are different](docs/SETUP.md#coming-from-version-1), and the iPhone has to be paired again.

## Connect your AI

In the folder of MirrorHand, run `.\start.cmd studio`, open the page AI Programs and press Connect. Or enter MirrorHand by hand:

```powershell
claude mcp add --scope user mirrorhand -- "C:\path\to\MirrorHand\.venv\Scripts\python.exe" "C:\path\to\MirrorHand\mcp_server.py"
codex mcp add mirrorhand -- "C:\path\to\MirrorHand\.venv\Scripts\python.exe" "C:\path\to\MirrorHand\mcp_server.py"
```

Claude Code needs a new session. Quit Claude Desktop completely, with a right click on its icon next to the clock, and start it again. [docs/CLIENTS.md](docs/CLIENTS.md) has the other programs. The ChatGPT website cannot use MirrorHand: it reaches only servers on the internet.

**Keep the MirrorHand window or the studio open while an AI works.** There, or in VS Code, you answer its questions. Without an answer in 45 seconds, the step does not happen.

## Measured

On an iPhone 14 Plus and a PC with nothing else to do, 64 of 64 touches hit their target, 54 to 62 ms after the command, and 9 of 9 apps were open after 1.45 to 2.2 s. On a busy PC, keys can repeat and taps can become long presses; [ADR 9](docs/adr/0009-touch-screen-and-keyboard.md#consequences) has all numbers and limits.

## In progress

- [The iPhone as a screen of the PC](docs/EXTEND.md), off until it has worked on an iPhone.
- [Mirroring that starts again by itself](docs/adr/0034-connect-again-by-itself.md) after a short break: «Connect Automatically» in the settings of the studio. With one click on the PC, the picture was back on an iPhone in about 10 s. Without the click it has only been tested with a drawn iPhone.
- Updates at the press of a button.

## Good to know

- MirrorHand costs nothing, but the plan of your AI does.
- You need no developer account at Apple.
- MirrorHand knows the screens from the iPhone 11 on. Only the iPhone 14 Plus has been tried. It cannot operate an iPad.
- An AI can buy something only if you say yes, have allowed purchases for good, or if MirrorHand overlooks the button.
- [How to remove it](docs/SETUP.md#stop-and-remove).

## Limits

- You unlock the iPhone and type passwords and codes yourself.
- iOS keeps protected content black in the picture, for example in banking and streaming apps.
- Some apps, such as Reddit, send only their video while mirrored. An AI can touch nothing then. Use their website in Safari.
- In landscape, an AI needs [AssistiveTouch](docs/SETUP.md#wide-layout), and that has not been tried on an iPhone to its end.
- MirrorHand can overlook a button that needs your approval: 3 of 60 on invented everyday screens, [more than half](docs/PRIVACY.md#how-well-approvals-work) on unusual ones. It can also overlook something private: [6 of 78](docs/PRIVACY.md#how-well-masking-works) pieces stayed readable in a test.
- Many guest networks keep PC and iPhone apart.
- An update of iOS can change what a Bluetooth touch screen may do.

## Privacy

- MirrorHand runs on your PC, without a server, an account or statistics. Windows itself recognises the text, without the internet.
- **What your AI reads goes to the company that runs it**, also names, messages and photos. Close private apps first.
- The steps of an AI stay for 7 days in `%USERPROFILE%\.mirrorhand`, with pictures and not encrypted. You can switch that off in the studio.
- Files, the clipboard and website tests cross your Wi-Fi without encryption. Use them only in a network that you trust.
- A program that runs under your Windows account can use the iPhone through MirrorHand. Web pages and other devices cannot.

## Contributing

Reports from other iPhones, PCs and Bluetooth adapters help most, see [CONTRIBUTING.md](CONTRIBUTING.md). It also has the agreement that pull requests need. For a security hole, see [SECURITY.md](SECURITY.md). The reasons behind the design are in [docs/adr](docs/adr/README.md).

## License

[Functional Source License, Version 1.1, MIT Future License](LICENSE) (FSL-1.1-MIT). You may use, change and share MirrorHand for free, also at work, but not offer it in a commercial product or service that competes with it. Copies and changed versions stay under this license, except for the parts named in [THIRD_PARTY.md](THIRD_PARTY.md), and each version becomes MIT two years after its release.

The license does not cover the [name and the logo](brand/README.md). Only the text in LICENSE is binding. The project is source available, not open source as defined by the OSI.

[THIRD_PARTY.md](THIRD_PARTY.md) lists the parts that come from others. UxPlay is a separate program under GPL-3.0-or-later.

iPhone, AirPlay and AssistiveTouch are trademarks of Apple Inc. IOS is a trademark of Cisco and is used by Apple under license. Microsoft and Windows are trademarks of the Microsoft group of companies, Bluetooth of Bluetooth SIG, Inc. Claude belongs to Anthropic, ChatGPT and Codex belong to OpenAI. None of them is connected with this project or endorses it.
