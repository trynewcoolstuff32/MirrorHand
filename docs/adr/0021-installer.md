# 21. One installer for everything

Status: accepted, 2026-12-23. The request for administrator rights was never confirmed by a person, see [Limits](#limits).

## Context

Until now, setup meant Python, Git, MSYS2, a build of UxPlay and a command line. The people MirrorHand is made for know none of that. They want to click once.

## Decision

One file, `MirrorHand-Setup-<version>.exe`, installs everything for the current user, without administrator rights. It shows one page with two check marks: start with Windows, and let the iPhone through the firewall. Then it installs and starts MirrorHand. German or English, as Windows is set.

### The installed folder

`%LOCALAPPDATA%\Programs\MirrorHand`. These places stay the same over all updates:

| Path | Content |
| --- | --- |
| `MirrorHand.exe`, `MirrorHand.ico` | the window; starts and ends the service |
| `python\python.exe` | the Python runtime; finds `mirrorhand` and the packages by itself, in every working folder |
| `python\pythonw.exe` | the same without a console, only for «Send to > iPhone» of the Explorer. It never listens, so it needs no firewall rule |
| `python\packages\` | NumPy, Pillow, winrt |
| `mirrorhand\` | our package |
| `uxplay\bin\uxplay.exe` | the receiver, a separate program (GPL), with its libraries |
| `uxplay\lib\gstreamer-1.0\` | the plugins of GStreamer |
| `uxplay\source\` | the source of UxPlay, our patches, the build scripts, the places of all other sources |
| `uxplay\licenses\` | licenses of UxPlay and its libraries |
| `vscode\` | the VS Code extension |
| `licenses\` | licenses of MirrorHand, of Python and its packages, and of the libraries in the window |

Settings, pairing and skills are not in there, but in `%USERPROFILE%\.mirrorhand`.

### What the parts can rely on

- **AI programs** get the command `<folder>\python\python.exe` with the arguments `-m mirrorhand.mcp`. In Python, that is `sys.executable`. No environment variable and no working folder is needed.
- **The service** is `<folder>\python\python.exe -m mirrorhand`, started by `MirrorHand.exe` without a console window (`CREATE_NO_WINDOW`). It starts a second one for the local API, `-m mirrorhand.backend`. There is no `pythonw.exe`: the firewall rule names `python.exe`.
- **Start with Windows** is the value `MirrorHand` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, with the command `"<folder>\MirrorHand.exe" --background`. That start shows no window, only the symbol in the taskbar corner. `mirrorhand/setup.py` reads and changes it.
- **The link in the start menu** carries the AppUserModelID `MirrorHand`. Without it, Windows shows no messages of the window. The window makes the key `HKCU\Software\Classes\AppUserModelId\MirrorHand` for them.
- **After installing and updating**, the installer starts `MirrorHand.exe` without arguments.
- **Before updating and removing**, the installer ends every program that runs from the folder, also the MCP servers that AI programs have started. UxPlay gets up to 3 s to say goodbye in the network. Then it waits up to 30 s until Windows lets go of the files: on the busy test PC, the ended window kept its own for 1 to 13 s.
- **After an installation that was killed**, for example by an empty battery, the next one clears away the parts it has left and its uninstaller. Inno Setup fills the list for the uninstaller only at the end, so an empty list tells. Removing then takes the folder away as well. Before, the folder and two files stayed behind for good. If the next one fails too, the list comes back for the one after it. It counts only beside `MirrorHand.exe` or its icon. So a first installation into a folder that `/DIR` names leaves alone what another program has left there in the same way. An update later clears it away; an uninstaller with an empty list removes nothing.
- **During an update**, the version before steps aside into `MirrorHand.old`. If somebody cancels the update, or if it fails, that version comes back and runs again. `python.exe` is copied last: an AI program that starts its server again in the middle of an update finds nothing, instead of one half of each version.
- **Removing** also takes away the start with Windows, the firewall rules, the key for messages, and the entries of the AI programs that start the Python of this folder. An entry of another MirrorHand on the same PC, such as one from source, stays, also if both are in the same file. So do the settings, unless the person says otherwise. The copies of the settings of AI programs go in any case, because they can contain keys. One stays if its file still names MirrorHand or cannot be read.
- **A receiver from elsewhere** is never used. MirrorHand from its source also takes the one in `C:\msys64`. On a PC without MSYS2, every user may create that folder, and their program would run in the name of the person.
- **Every file** that git knows under `mirrorhand/` and `vscode/` comes along, also pages and scripts. `tests/test_installer.py` compares each one with the installed one.

To end the parts, the installer does not call `python -m mirrorhand stop`. That command reaches only the service on the port 8765, which can also be another MirrorHand. The window would start the service again after a second. And the servers of AI programs would still run.

### Not as administrator

Somebody may choose «Run as administrator» although nothing asks for it. Then MirrorHand would run with all rights, or it would be installed for another account, whose password was typed in. So the installer says that a double click is enough, and ends. It goes by the kind of its token (`TokenElevationTypeFull`). With the built-in administrator, or where user account control is switched off, everything runs with these rights. There it goes on, because nobody could start it differently.

### Inno Setup

The installer is made with [Inno Setup](https://jrsoftware.org/isinfo.php) 7.1.1. It can do all of this, speaks German, and needs 1.3 MB. It is free for every use, also for programs that are sold.

- MSIX, the format of the Microsoft Store, refuses to install without a certificate. AI programs could not start a Python inside it by its path.
- An MSI package needs a second program around it for two languages and for starting MirrorHand afterwards.
- One big exe that unpacks itself at every start, as PyInstaller makes it, would unpack 118 MB each time.

### The firewall

The iPhone opens connections to the PC. Windows blocks them until there is a rule, and only an administrator can make one. There is one rule for `uxplay.exe` and one for `python.exe`: incoming, all protocols and ports, private networks only, and only from devices of the same subnet. The rules name programs instead of ports, because the pages for files and website tests use random ports. A router with several subnets keeps the iPhone out this way, but there the iPhone does not find the PC either: that search does not leave its subnet.

`mirrorhand/setup.py` asks the firewall of Windows itself to make the rules. So the question of Windows names «Windows Defender Firewall» by Microsoft, and none of our programs ever runs as administrator. If the person says no, everything else is installed. The same function can ask again later. It also takes away rules that block these two programs: Windows makes such rules when somebody presses «Cancel».

Windows marks many networks as public, and in those our rules do not count. Then its firewall asks a second question at the first connection. The page of the installer therefore shows both questions beforehand, with what to press.

A silent installation, such as an update, never asks. Neither does a silent removal, so the rules stay then, as after a no. After a removal with windows, a message says that rules may be left and where to delete them. It also comes if the firewall gives no answer. If the bundled Python does not start any more, another message names the entries of the AI programs too. A silent removal writes both into its log, if there is one.

### Updates

MirrorHand looks for a new version only when the person presses the button. It never does that by itself. `mirrorhand/update.py` is the only module that reaches the internet.

Next to each installer lies a small text: one line with version, size and SHA-256, and an RSA signature of that line (3072 bits, PKCS#1 v1.5). MirrorHand checks the signature before it fetches anything, and the SHA-256 before it starts anything. It never installs a version that is older than its own or the same. The key is on the owner's PC and not at GitHub.

Whoever takes over the GitHub account can therefore not publish a program of their own. But they can hold a new version back: they leave the old text in its place, or put back that of a version in between, and the button says that there is nothing newer. The signed line has no date that would show this. Only a second place to ask would help, and there is none.

- The `curl.exe` of Windows does the download. A new Windows only gets some certificates when one of its own programs needs them. Python does not find them until then.
- The check of the signature has 4 lines of Python. A package for it would add about 10 MB. The key is made with RSA because the PowerShell of every Windows can sign with it.

The backend starts the installer, and Windows ends the backend together with the service. `CREATE_BREAKAWAY_FROM_JOB` lets the installer out of both jobs. `tests/test_update.py` starts window, service and backend with the same jobs, ends them, and looks whether the installer goes on.

### A small FFmpeg

UxPlay needs FFmpeg for the sound of the iPhone (AAC-ELD). The one of MSYS2 also contains encoders for dozens of formats, and Windows does not load it without their libraries: 101 files with 137 MB. `uxplay/bundle.py` puts small libraries in their place that have the same function names and do nothing, 144 KB together. FFmpeg calls them only when it encodes in such a format, and nobody does that here.

A build of FFmpeg from its source, with only the three decoders, would be cleaner and a few MB in size. It is not done yet.

### User names in other scripts

UxPlay opens its files with the old functions of C. They read a path in the code page of Windows, which knows only some letters. With a home folder named «Иван Петров» on a German Windows, UxPlay looked for its key in `???? ??????` and saved nothing. Then the iPhone would need the PIN after every start. So UxPlay now runs inside `%USERPROFILE%\.mirrorhand` and calls that folder `.`. The program folder may have such a name: the bundled GStreamer found its plugins there.

### The first start

The virus scanner of Windows reads every file at its first use, and GStreamer makes a list of its plugins. For the 83 files that UxPlay loads first, this took between 3 and 78 s on the test PC, depending on its load. Nobody can use the picture before that.

At first the installer waited for it. One whole installation took 181 s this way: 2 s for the start, 64 s for the files, and 115 s for the first start of Python and this list. That was on a very busy PC. With little load, new copies of the same files took 4.3 and 3.0 s for these two. Now the installer asks about the firewall, starts MirrorHand and ends. The list is made while the person changes the settings on the iPhone. MirrorHand waits up to 300 s for it, and until UxPlay runs, the window says that the receiver is starting. So nobody looks for MirrorHand in the list of the iPhone too early.

### What it is built from

`requirements.lock` has the versions and hashes of the Python packages, and `installer/build.py` stops if others are installed. It looks for the name of the person who builds it, and for libraries that a new PC does not have, before it packs. If it finds something, there is no installer. One that was packed quickly for a try is called `MirrorHand-Try-<version>.exe`, and `sign.ps1` refuses that name.

## Consequences

Version 0.2.0, measured on 2026-12-23:

| Part | Files | Size |
| --- | --- | --- |
| Python with NumPy, Pillow and winrt | 616 | 66.3 MB |
| UxPlay with GStreamer and FFmpeg | 118 | 49.8 MB |
| `mirrorhand` | 56 | 1.3 MB |
| `MirrorHand.exe` and its icon | 2 | 0.9 MB |
| licenses and the VS Code extension | 41 | 0.2 MB |
| **installed** | 833 | 118.5 MB |
| **`MirrorHand-Setup-0.2.0.exe`** | 1 | 37.4 MB |

With the whole FFmpeg of MSYS2, UxPlay alone would be 186 MB, and 48 MB packed.

## Limits

- **Not confirmed by a person:** the question for administrator rights. Everything around it was tested: the rule as Windows reads it, the refusal, a rule that blocks, a public network. The test that really adds and removes rules is in `tests/test_setup.py` and runs in a console with administrator rights.
- **Not tried on a PC without MSYS2 and Python.** The parts ran in an environment without any of their folders, and every library they load came from the installed folder or from Windows.
- The installer has no code signing certificate, so Windows warns. [RELEASE.md](../RELEASE.md#what-windows-shows) says what people see.
- **One person at a time.** If somebody else uses the same PC, they install MirrorHand for themselves. But the Bluetooth adapter and the port 8765 belong to the whole PC. While MirrorHand runs for one signed-in user, the window of another one says that it is starting, and gets no further. `python -m mirrorhand.doctor` names the reason. A port for each user would not help: two keyboards named MirrorHand on one adapter.
- **The rules trust a folder that the user can write to.** Whoever can start programs as this user can use the bundled `python.exe` to wait for connections from the same private network, on every port. Without the rule, Windows would ask first. A folder that only an administrator can change would close this gap, but then every update would need one.
- **Only read back from Windows:** that the rules let in only devices of the same subnet. No iPhone has connected through such a rule yet.
- **Python 3.13.17 is the last 3.13 that python.org offers as a package for Windows.** Later fixes of 3.13 come only as source. Moving to 3.14 needs other files of NumPy, Pillow and `winrt-runtime`, and a new round of tests.
- **The build trusts MSYS2** and the PC of the owner. Nothing pins the versions of the libraries there; `uxplay\source\LIBRARIES.md` in the installed folder names them.
- An update ends a step that is running on the iPhone. The window should offer it only while nothing runs.
- If the PC loses its power in the middle of an update, MirrorHand has to be installed once more. The settings stay.
- An installation that is killed before `MirrorHand.exe` or its icon is there still leaves its uninstaller behind for good. In the one that was killed on the test PC, both were there already, but nobody has measured how early they come.
- Without the rules, for example after a no, Windows may ask on its own when `uxplay.exe` or `python.exe` first waits for connections from the network. That has not been looked at with the installed folder. What listens only on this PC itself needs no rule.
- If the key for updates is lost, nobody gets updates through the button any more.
- Windows on ARM runs the programs through its translation. Not tried.
