# 19. Files and clipboard over the Wi-Fi, questions through the person's AI program

Status: proposed, 2026-12-22. Tested with a real server, real files and the page in Edge. Not yet tried on an iPhone, and not with the real AI programs.

## Context

MirrorHand shall exchange files and the clipboard with the iPhone, without an app on it. Bluetooth types 56 to 106 characters per second, measured on a device, but no emoji and no files. AirPlay only sends.

iOS shares its clipboard only with other Apple devices. A web page gets at it when somebody presses Cmd+C or Cmd+V, without a question from iOS. If a script reads it, iOS asks. MirrorHand can open Safari and press these keys.

The person also wants to ask an AI about a part of the screen. They have a plan for Claude or ChatGPT, and MirrorHand has no servers.

## Decision

- `share.py` starts a small web server for one exchange, on the PC's address in the Wi-Fi. MirrorHand opens its page in a new Safari tab and closes it afterwards.
- Up to 400 characters are typed. That takes at most as long as the 7.3 s measured for the way through Safari, leaves the screen alone and does not use the Wi-Fi.
- A folder is packed into a ZIP file on the disk before the page opens, and not on the way. So its size is known, and a break can go on in the middle. Photos, videos and what is packed already are not packed again.
- The page reports what has happened. MirrorHand waits for that and not for text in the picture.
- An upload is written at the place where the last one broke off. So a break and a reload need no special case.
- Protection: a secret of 96 bits per exchange, one device, 10 minutes, no path from outside, limits, the mark of the web. [SHARING.md](../SHARING.md#security) has the details.
- In a network that Windows treats as public or does not know, exchanges of the person stay possible, and a notification says once per network that others could read them. An AI needs a yes, once per session and network. Closing Safari there would leave no way at all in a hotel, and Windows often calls the Wi-Fi at home public.
- Only the standard library of Python. The page is one file without a framework.
- The way back to the app from before is a parameter, because it is the least certain step.
- `ask.py` starts the `claude` or `codex` of the person, without tools. MirrorHand needs no key and stores none.

Considered and left out:

- https: a public certificate for a home address does not exist. An own one needs a profile on the iPhone and a setting that trusts it for everything.
- A Shortcut on the iPhone: works without Safari, but the person has to install it, and iOS asks before it uses the network. Since then it was added as a second way, see [ADR 30](0030-shortcut-as-bridge.md).
- A service in the internet: private files would leave the house.
- `share.html` as text in `share.py`: a file of its own can be opened, checked and changed like every other page. It has to be shipped next to `share.py`.

## Consequences

- Safari comes to the front for a few seconds.
- The firewall must allow the program that runs MirrorHand, on every port. The setup has to create that rule or explain it.
- The tests start Microsoft Edge without a window. Without Edge they skip the page.
- Three things stay replaceable for the app: `host`, `can_type` and `back`.

## Limits

- http is not encrypted. Others in the same Wi-Fi can listen in if they have the means.
- «pasted» means that Cmd+V was pressed, not that the app took the text.
- What only a device can tell is listed in [SHARING.md](../SHARING.md#what-only-a-device-can-tell).
- `codex` reports one of its tools as on although it is switched off. If that tool works, it can read files of the person.
- A text on the screen can try to steer the answer of the AI. The answer triggers nothing.
