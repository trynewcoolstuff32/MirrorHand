# 44. MirrorHand types the PIN of its own receiver

Status: accepted, 2026-12-24. Tested with a drawn Bluetooth and with what UxPlay prints when a program asks it for the PIN. Not tried on an iPhone yet, see Limits.

## Context

At the first mirroring, the iPhone asks for the PIN of the receiver ([decision 5](0005-no-bonjour-own-pin.md)). The person reads four digits on the PC and types them on the iPhone. The iPhone is paired over Bluetooth by then, so MirrorHand has a keyboard there and knows the PIN: it is its own.

The danger is the lock screen. There, the iPhone takes digits for its passcode, and after some wrong ones it stays locked for minutes. Bluetooth does not tell whether an iPhone is locked.

## Decision

UxPlay prints a line when somebody asks for the PIN. MirrorHand then waits 1 s for the field to appear and types the four digits. `mirrorhand/pin.py` does that only if all of this is true, and checks it again before each digit:

- The setting `type_pin` is on. It is from the start.
- The person has begun to connect within the last 60 s: a window has sent `POST /v1/expect`, or `POST /v1/connect` for its button. As soon as an iPhone has got in, this is over. What MirrorHand does by itself does not count.
- Exactly one iPhone is connected over Bluetooth, and it is the one in use. With two, nobody knows which one asks.
- The question is at most 20 s old and still open. It ends when somebody answers it, gets in, or nobody is connected to the receiver any more. An iPhone that has just been touched for this locks itself after 30 s at the earliest.
- No iPhone is mirrored.
- MirrorHand has not typed the PIN yet, or an iPhone has got in since. So a PIN that did not help is never typed a second time, however often somebody asks.

It types nothing but the four digits, no Enter: in a chat that would send them, and on a lock screen with a passcode of letters it would try them.

The window shows the PIN all the same. Whoever is quicker than MirrorHand, or for whom one of these conditions is not met, types it as before. The log says why MirrorHand left it to the person, without the PIN.

Why this does not make the PIN useless: it keeps strangers in the Wi-Fi from sending their picture to this PC, which an AI would then take for the iPhone. A stranger does not get to know the PIN this way. MirrorHand types it only on the iPhone that is paired with this PC over Bluetooth, and that pairing was confirmed by the person on both devices.

The idea comes from another project under the GPL. Nobody has read or taken over its code.

Considered and left out:

- No PIN at all: then anybody in the Wi-Fi could show this PC a picture.
- Typing it whenever the iPhone asks, without a sign from the person: a stranger could cause wrong tries on a locked iPhone.
- Waiting for a picture to see whether the field is there: there is no picture before the PIN is right.

## Consequences

- At the first start, the person chooses MirrorHand in the Control Center and has nothing to type.
- A window has to say that the person is connecting, see «First start» in [API.md](../API.md#first-start). The one of MirrorHand does so only with its button for `POST /v1/connect` until it has a guide for the first start.

## Limits

- UxPlay does not say who asks. If a stranger in the Wi-Fi chooses this PC within these 60 s, and the own iPhone is locked, it gets one wrong try of its passcode. If it is unlocked, the four digits land in whatever is open, where the person sees them. Both can happen once until an iPhone has got in.
- On an iPhone it is open whether the field takes the keys of a Bluetooth keyboard, whether the question comes at the moment the field appears, whether 1 s is enough, and whether iOS goes on after the fourth digit. If it does not, the person taps OK.
- It is also open whether the iPhone keeps its connection while its field is open. If it hangs up at once, MirrorHand types nothing, and the log says that no iPhone waits for it any more.
- The digits depend on the keyboard layout. For a new iPhone that is a guess from Windows. It only matters where digits need Shift, for example in French.
