# Setup guide

This guide takes you from a fresh Windows PC to an AI agent that uses your iPhone. It takes about 30 minutes, most of it downloads. Agents: read [AGENTS.md](../AGENTS.md) instead; it lists which steps need the human.

## What you need

| Item | Notes |
| --- | --- |
| Windows 10 (2004 or later) or Windows 11, 64-bit | |
| Bluetooth adapter with LE peripheral role | Many built-in adapters support it. The keyboard window logs `Peripherie: True` at the start if yours does. |
| iPhone | Tested with an iPhone 14 Plus on iOS 26. No app, no jailbreak, no cable. |
| PC and iPhone in the same Wi-Fi | On the go: Windows mobile hotspot, iPhone joins it. |
| An MCP client | Claude Code, Claude Desktop, Codex, the ChatGPT desktop app or any other that starts local servers. |

## Part 1: Downloads on the PC

Clone the project inside your user profile, for example to `C:\Users\<you>\mirrorhand-mcp`, and not into a OneDrive folder. The control token and the log stay private there.

Install these four things. The commands work in PowerShell.

1. **Python 3.13** from [python.org](https://www.python.org/downloads/windows/). Tick «Add python.exe to PATH».
2. **Git** from [git-scm.com](https://git-scm.com/download/win), or `winget install Git.Git`.
3. **MSYS2** from [msys2.org](https://www.msys2.org), installed to `C:\msys64` (the default). It builds the screen mirroring receiver.
4. **Apple Bonjour Print Services for Windows 2.0.2** (`BonjourPSSetup.exe`, from Apple's support site). It lets the iPhone find the PC for screen mirroring. Apple does not allow us to ship it, so install it yourself.

Then get the project and build it:

```powershell
git clone https://github.com/trynewcoolstuff32/MirrorHand mirrorhand-mcp
cd mirrorhand-mcp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-screen.txt
.\build.cmd
```

`build.cmd` downloads about 430 MB of MSYS2 packages and builds UxPlay. It takes 5 to 15 minutes. Run it again after an MSYS2 update.

Text recognition uses the Windows OCR. It needs an installed Windows display language with OCR support, such as English or German. Error `KEINE_OCR_SPRACHE` means none is installed: Settings > Time & language > Language & region > Add a language.

## Part 2: Settings on the iPhone

1. **AssistiveTouch**, now: Settings > Accessibility > Touch > AssistiveTouch > On.
   The agent moves a mouse pointer. Without AssistiveTouch, iOS shows no pointer and ignores clicks.
2. **Hardware keyboard layout**, after pairing in Part 3: Settings > General > Keyboard > Hardware Keyboard. The menu appears only while a keyboard is connected.
   Pick **Swiss German** (the tool's default) or **U.S.** If you pick U.S., run `.\.venv\Scripts\python.exe hid_ctl.py layout us` after each start.

Optional:

- **Hide the floating button:** on the AssistiveTouch page, section Pointer Devices, turn **Always Show Menu** off («Menü immer einblenden» in German). Leave AssistiveTouch itself on: without it there is no pointer. The round button otherwise covers content, and a tap that lands on it opens its menu.
- **Zoom** (Accessibility > Zoom > On) for touch mode, see [Touch mode](#touch-mode-experimental). If the screen zooms in, double-tap with three fingers.
- **Screen sharing notifications off:** Settings > Notifications > Screen Sharing > Allow Notifications off. Private messages then stay out of the mirror window.

## Part 3: Start and pair

1. **Close the Windows Settings app.** While its Bluetooth page is open, the PC is also visible as a classic Bluetooth device, and the iPhone may pair with that one instead. See [Troubleshooting](#the-iphone-says-connected-but-nothing-happens).
2. Start the tool:

   ```powershell
   .\start.cmd
   ```

   Two windows open: «MirrorHand keyboard and mouse» and «MirrorHand mirror». Allow UxPlay in the Windows firewall prompt for **private networks only**.
3. **Pair over Bluetooth:** on the iPhone, Settings > Bluetooth, tap your PC's name under «Other Devices». Confirm on both devices if asked. **The list may show the PC's name twice** (classic Bluetooth and the keyboard part). Pair both. Later starts reconnect by themselves within a second.
4. **Keyboard layout:** now set the hardware keyboard layout (Part 2, item 2).
5. **Mirror the screen:** Control Center > Screen Mirroring > «MirrorHand». Type the four-digit PIN shown in the console window «MirrorHand mirror». The PIN is asked only once.

## Part 4: Check

```powershell
.\.venv\Scripts\python.exe hid_ctl.py status
```

`verbunden` must show `1` for `tastatur`, `maus` and `consumer`. `touch` shows `aus` unless the keyboard part was started with `--touch`. `0` everywhere means the iPhone is not connected to the keyboard part.

```powershell
.\.venv\Scripts\python.exe screen.py look
.\.venv\Scripts\python.exe screen.py calib
.\.venv\Scripts\python.exe hid_ctl.py consumer home
```

`look` prints the screen as text. `calib` finds the pointer and measures the mouse axes. `consumer home` goes to the home screen.

## Part 5: Connect your AI agent

Claude Code:

```powershell
claude mcp add mirrorhand -- "C:\path\to\mirrorhand-mcp\.venv\Scripts\python.exe" "C:\path\to\mirrorhand-mcp\mcp_server.py"
```

Codex (GPT):

```powershell
codex mcp add mirrorhand -- "C:\path\to\mirrorhand-mcp\.venv\Scripts\python.exe" "C:\path\to\mirrorhand-mcp\mcp_server.py"
```

This writes the server to `~/.codex/config.toml`, on Windows `C:\Users\<you>\.codex\config.toml`. Add the last two lines there by hand. Codex otherwise stops a tool call after 60 seconds, and a long `act` call can take longer. With `writes`, Codex asks you before every `act`; `look` and `zoom` only read and run without a prompt. This does not apply if you run Codex with full access and approvals turned off: then `act` runs without asking. `writes` needs Codex 0.144.0 or newer.

```toml
[mcp_servers.mirrorhand]
command = 'C:\path\to\mirrorhand-mcp\.venv\Scripts\python.exe'
args = ['C:\path\to\mirrorhand-mcp\mcp_server.py']
tool_timeout_sec = 180
default_tools_approval_mode = "writes"
```

Check it with `codex mcp list`, or with `/mcp` inside Codex.

The Codex IDE extension and the ChatGPT desktop app read the same file. You can also add the server there: in the desktop app under Settings > MCP servers > Add server, in the IDE extension through the gear menu > MCP servers, type STDIO; restart the app or extension afterwards. The ChatGPT website cannot use MirrorHand, because it only connects to remote servers.

Other MCP clients: register a stdio server with the same command and arguments. Then ask, for example: «Open the Calculator on my iPhone and compute 12 times 34.»

`start.cmd` must be running while the agent works. The MCP server does not start it.

## Touch mode (experimental)

The keyboard part also offers a touch screen. [IceScreen Touch](https://github.com/shinplaster/IceScreenTouch) reports that iOS takes such a touch screen as real touches at exact positions when **Zoom** is on. Not yet verified with MirrorHand. If it works: no pointer search, one report per tap, and swipes. Portrait only.

```powershell
.\.venv\Scripts\python.exe hid_peripheral.py --touch   # instead of the keyboard window; the mirror still needs `start.cmd mirror`; then forget and pair again
.\.venv\Scripts\python.exe screen.py mode touch
.\.venv\Scripts\python.exe screen.py swipe 400 600 100 600
```

`mode mouse` switches back. The setting is stored in `.screen_state.json`. If you update from a version without the touch screen, forget the PC on the iPhone and pair again: iOS caches the old device description. `BLUETOOTH_FEHLER Touch nicht abonniert` means exactly that. `BLUETOOTH_FEHLER Touch ist aus` means the keyboard part runs without `--touch`.

## Troubleshooting

### The iPhone says «Connected» but nothing happens

`hid_ctl.py status` shows `0` everywhere. The iPhone paired only with the PC's classic Bluetooth, the way headphones or Phone Link do, and never looked at the keyboard part. Or Windows still keeps an old pairing that the iPhone has forgotten.

1. Windows: Settings > Bluetooth & devices > Devices > every entry of this iPhone > Remove device. Close Settings.
2. iPhone: Settings > Bluetooth > (i) next to the PC > Forget This Device.
3. iPhone: tap the PC under «Other Devices». If its name appears twice, pair both entries.

### The iPhone does not list «MirrorHand» under Screen Mirroring

- PC and iPhone must be in the same network, and the network must allow traffic between devices. Hotel, train and library Wi-Fi often do not. Use the Windows mobile hotspot.
- Check that Bonjour is installed (service «Bonjour Service» running).
- Check the firewall rule for UxPlay on private networks.
- Bonjour may announce the PC only on virtual network adapters (WSL, Hyper-V, VPN) and not on Wi-Fi, for example after the Wi-Fi reconnects. Check it: `dns-sd -G v4 "$env:COMPUTERNAME.local"` must list the PC's Wi-Fi address; stop it with Ctrl+C. If the address is missing, close the mirror window, restart the service in a PowerShell opened as administrator, then start the mirror again:

  ```powershell
  Restart-Service "Bonjour Service"
  ```

  ```powershell
  .\start.cmd mirror
  ```

### `KEIN_SPIEGELFENSTER` or `SPIEGELFENSTER_MINIMIERT`

The mirror window is closed or minimized. It may sit behind other windows, but not be minimized.

### Taps land a bit off

Run `screen.py calib` again, for example after rotating the iPhone or changing the pointer tracking speed. Very fast tracking speeds can end in `NICHT_ERREICHT`; pick a medium one.

If the pointer is not found at all, check that AssistiveTouch is still on. Turning off **Always Show Menu** hides only the button; turning off AssistiveTouch removes the pointer too.

### Capital letters or symbols come out wrong

Check the hardware keyboard layout on the iPhone (Part 2) and the layout that `hid_ctl.py status` shows. `hid_ctl.py layout ch` or `hid_ctl.py layout us` changes it.

## Update

```powershell
git pull
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-screen.txt
```

Then restart `start.cmd` and your AI client. Without the second line, new packages may be missing and reading the screen gets slow.

## Stop

Close both windows, or press Ctrl+C in them. The iPhone disconnects. Nothing keeps running in the background.
