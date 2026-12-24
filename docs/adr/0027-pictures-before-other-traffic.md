# 27. Pictures before other traffic

Status: accepted, 2026-12-23. Measured on one PC and one iPhone, a direct comparison is missing.

## Context

The picture stood still for 387 to 2427 ms at times, without an error anywhere. The Wi-Fi adapter of the test PC, a Realtek adapter, held back ordinary packets from the PC to the router for 100 to 1500 ms. The PC hardly sends anything during mirroring, only acknowledgements. But when they come late, the iPhone waits with its next pictures.

Wi-Fi has four classes of traffic. The one for audio and video did not wait at the same moments.

## Decision

UxPlay asks Windows for the class «audio and video» on every connection it accepts (qWAVE, `QOSAddSocketToFlow`). That needs no administrator rights and no setting. The change has 40 lines and lies in `uxplay/qos.patch`. `build.sh` applies it to the fixed commit.

A second patch, `uxplay/asleep.patch`, prints a line when the iPhone pauses its picture and when it goes on. UxPlay knew this but said nothing. `mirrorhand/airplay.py` reads the lines and tells a locked iPhone from a broken connection.

A third one, `uxplay/sockets.patch`, takes the old library wsock32 away. With it, Windows sent the announcement of the receiver out on whatever network card came first, and after a restart no iPhone saw MirrorHand.

The patches are under the license of UxPlay, GPL-3.0-or-later. Each one begins with two lines that say who changed what, and when, as section 5a of that license asks.

## Consequences

- 8 runs of 15 to 30 s had 59.9 to 60.0 pictures per second and a longest gap of 65 ms. In four of these runs, ordinary packets were measured at the same time: 34, 97, 68 and 2 % of them took over 60 ms.
- If Windows refuses the class, UxPlay works as before.
- A new version of UxPlay needs the patches again, unless its makers take them over. They are not offered to them yet.

## Limits

- The old and the new build were not compared at the same moment. The adapter has good and bad hours, so part of the difference may be luck.
- Only the direction from the PC to the router changes. A router that holds back packets to the iPhone is not helped.
- The lines about a locked iPhone are tested as texts only. The iPhone was never locked during the tests.
