# 30. A shortcut as the bridge to the iPhone

Status: proposed, 2026-12-23. Tested with a real server, real files and a program that carries out the table in [SHORTCUT.md](../SHORTCUT.md) line by line. Not yet tried on an iPhone.

## Context

Files and long texts go through a page in Safari, see [ADR 19](0019-files-and-clipboard-over-wifi.md). That brings Safari to the front for a few seconds, and the person has to save each file by hand. They want to drop a file on the picture of the iPhone and find it there, and to send something back just as quickly.

AirDrop and the shared clipboard of Apple devices need keys from the person's Apple account and Apple's own radio protocol. A PC cannot take part. An app of our own would need a Mac to build it, a paid account and an installation.

The Shortcuts app is on every iPhone. It can fetch an address, save a file, use the clipboard, show a notification and take things from the share sheet.

## Decision

- One shortcut runs in a loop: ask the PC, do one thing, ask again. The next question is the receipt. The shortcut knows nine words. Everything else is decided in `bridge.py`, so a new version of MirrorHand needs no new shortcut.
- MirrorHand starts it through the search of the iPhone, as a person would. If it is still running, it gets the next task without a new start.
- `share.py` takes over whatever the shortcut has not done: after 6 s without a first question, or 20 s of silence. The person sees Safari and no error. What has failed twice in a row is left alone for an hour, or until the person starts the shortcut.
- `exchange.py` offers both to the window through the local API, so that nobody has to know which one has done it. It uses the iPhone under the name «MirrorHand», like an AI: a touch of the person ends it. An AI at work makes way.
- The step `paste` of an AI always goes over Safari. Its MCP server is a process of its own, and only one process can have the port of the shortcut.
- A cancelled call ends within 0.2 s, also while it waits for the shortcut. After that nothing goes on over Safari.
- The first start is a test. A text goes into the clipboard of the iPhone and must come back, then a file is saved. MirrorHand uses the shortcut only after that.
- The key stands behind the `#` in the address of step 1, a part that programs do not send. The proof is the SHA-256 of the key and a random address that counts once, because a hash is what Shortcuts offers for this.
- The port is fixed, because it stands in the shortcut. It is open only after a key was made, only at a private address of the PC, and only in a network that Windows treats as private. In a café the address is just as private as at home, so the address alone says nothing.
- The person can allow a single public network. We keep the number by which Windows knows it and not its name, because anybody can give a Wi-Fi the same name. MirrorHand never changes how Windows rates a network.
- If the port is closed or taken, the shortcut is not started at all, and everything goes over Safari at once.
- Whoever is refused gets no answer at all. Shortcuts takes everything it gets for the content, so an error page would become a file.
- The test program reads the table from the guide. A mistake in the guide is a failed test.

Considered and left out:

- One shortcut per task: each one is simple, but the person would have to install and allow five of them.
- A word that starts any shortcut by its name: whoever pretends to be the PC could then start everything the person has, for example a shortcut that opens a door. `ask` always means «MirrorHand Ask».
- Encryption: Shortcuts has no action for it. https needs a certificate that the iPhone trusts. That takes a profile, the passcode and a switch in the settings. An authority of our own that may only vouch for the name of this PC is the next step, if the person wants it.
- A shortcut that waits all the time: iOS ends it when the iPhone locks, and after about 10 minutes. Since [ADR 38](0038-copy-without-opening-anything.md) it waits as long as iOS lets it, and is started again when it is needed.
- Starting Screen Mirroring: no version of iOS up to 27 has an action for it. MirrorHand has to tap it in the Control Center, see [ADR 34](0034-connect-again-by-itself.md).
- A file with the finished shortcut: iOS opens it only if it was signed on a Mac or by a service in the internet, which would see the key.

## Consequences

- The person sets it up once. We estimate 20 minutes by hand. With a link from Apple it is two taps, but that is a publication, so only the person can make one.
- Both web servers share one base in `share.py`.
- `clipboard.py` puts what has arrived into the clipboard of Windows. It stays on this PC and does not go to the cloud clipboard.
- The PC decides about the notification «Connected». The switch is `notify.phone` in `settings.json`. After less than 10 minutes away there is none.
- The Windows firewall must let MirrorHand accept connections, and the Wi-Fi has to be a private network, or one that the person has allowed.
- The question how Windows rates the network takes 0.15 to 0.5 s on our PC. It is asked when the address changes, 5 s later, and then every 30 s. A network that becomes public stays open for up to 30 s.

## Limits

- http is not encrypted. Others in the same Wi-Fi can listen in if they have the means, and whoever pretends to be the PC can read the clipboard when the shortcut asks for it.
- The test program behaves as Apple's guide and reports of others describe it. Where we only assume something, its code says so. [SHORTCUT.md](../SHORTCUT.md#what-only-a-device-can-tell) lists what a device has to show.
- «Save File» works without a question only if Apple's cloud drive is turned on.
- iOS ends actions that need too much memory. Nobody has published the limit, so more than 100 MB never go through the shortcut, neither to save nor for the clipboard.
- Fetching the clipboard shows the search of the iPhone for 1 to 3 s, unless the shortcut is still awake.
- If the person starts the shortcut within 3 s after MirrorHand has used it, it takes this for its own start and does not fetch the clipboard.
