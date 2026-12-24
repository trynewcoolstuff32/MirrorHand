# 5. UxPlay without Bonjour, PIN chosen by us

Status: accepted, 2026-12-22. Since version 2, `mirrorhand/airplay.py` does what `mirror.py` did, and the identity is in `%USERPROFILE%\.mirrorhand\receiver.json`.

## Context

Setup needed Apple's Bonjour installer, by hand, because Apple forbids passing it on. UxPlay 1.74 can announce itself. Also, the iPhone asks for the PIN before it opens a connection. UxPlay writes its random PIN only after the connection, so the user saw a question without an answer.

## Decision

- Build UxPlay with its own network discovery (`-DUSE_DNS_SD=0`).
- MirrorHand picks a random four-digit PIN at every start, passes it to UxPlay and shows it until a picture arrives. It also types it on the iPhone, see [decision 44](0044-type-the-pin.md).
- MirrorHand repeats the announcement of the receiver, see [decision 10](0010-pictures-over-a-pipe.md).
- MirrorHand gives the receiver a random identity that stays, and lets UxPlay keep a random key. Otherwise UxPlay uses the address of the first network adapter. On a PC with WSL or Hyper-V that is a virtual one that changes with every restart, and the iPhone would ask for the PIN again.

## Consequences

- One installation step less. Tested with an iPhone 14 Plus on iOS 26: found, paired and mirrored.
- The answer to the iPhone's search contains name, port and address of the PC, all from UxPlay itself.

## Limits

- The PIN stays the same while the receiver runs. Someone in the same network could try all 9000 values. Success would not show them the iPhone. But the PC would show their screen, and the agent would read it and act on the real iPhone.
- UxPlay's own discovery skips adapters without a gateway and adapters with «Virtual» in their name. The Windows mobile hotspot probably falls under this, so the iPhone would not find the PC there. Read in the source, not tried.
- Measured on a PC where the Bonjour service was also running. A PC without it is not tested yet.
