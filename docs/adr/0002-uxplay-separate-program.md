# 2. UxPlay as a separate program

Status: accepted, 2026-12-22 (written down afterwards). [Decision 10](0010-pictures-over-a-pipe.md) says how its pictures get to MirrorHand today.

## Context

UxPlay is a working AirPlay receiver under GPL-3.0-or-later. MirrorHand has a different license. An own receiver would need Apple's copy protection FairPlay.

## Decision

UxPlay runs as its own process. MirrorHand starts it and reads its pictures from a pipe, in version 1 from its window. No code is linked or copied.

## Consequences

- The licenses stay separate.
- A bundle that contains UxPlay must include its license text and offer its source code, see THIRD_PARTY.md.
- UxPlay can be updated on its own.

## Limits

- What UxPlay reports about the iPhone reaches MirrorHand only as lines of text. The patches in `uxplay/` add what was missing there, and they have to be brought along with every new version of UxPlay.
