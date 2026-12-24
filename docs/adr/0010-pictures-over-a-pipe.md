# 10. Pictures over a pipe and shared memory

Status: accepted, 2026-12-23. Measured on one PC with Windows 11 and one iPhone 14 Plus with iOS 26.

## Context

Version 1 let UxPlay open a window and photographed it. The window had to stay open, must not be minimized, and its edges and black bars had to be cut away. A movement was in the picture after 516 ms (median of 12, see [decision 8](0008-low-delay.md)).

Now several readers need the picture at the same time: a server for each AI program, the window, the local API and the diagnosis.

## Decision

- UxPlay gets no window. Its video pipeline ends in a named pipe, with a small header before each picture (GStreamer Data Protocol, 62 bytes). `mirrorhand/airplay.py` reads the pipe.
- The pictures go straight from the pipe into shared memory, without a copy in between: 4096 bytes for the header and three places for pictures, which are used in turn. Each place has 16.8 MB, enough for 1400 × 3000 pixels. `mirrorhand/frames.py` describes the layout, which the window reads too.
- One program writes, any number of them read. Two Windows events wake the readers. The header counts all pictures, and separately those that differ from the one before: an iPhone whose screen holds still sends 37 equal ones per second.
- Two queues in the pipeline throw old pictures away. A slow reader never delays a new picture.
- The PC offers 2560 × 1440 at 60 pictures per second, if the person has set nothing else. The iPhone fits its screen into it and sends 666 × 1440.
- UxPlay opens a new pipe as soon as a mirroring has ended. For 3 s after the end, a picture from an older pipe does not count: it is a late one of the iPhone before, not one of the iPhone that has just asked. If UxPlay goes on with the same pipe, which its source allows after a broken connection, the picture counts once the 3 s are over.
- MirrorHand looks at the network every 5 s, also during a mirroring. If it has changed or was away, UxPlay starts again as soon as no iPhone is mirrored, because it announces itself only when it starts.
- UxPlay's announcement is valid for 120 s, and it never repeats it (listened for 560 s). It answers every question, though, and always to the whole network (15 of 15). So while the receiver waits, MirrorHand asks every 20 s who offers `_airplay` and `_raop`. These questions have a reach (TTL) of 0 and stay inside the PC. The answers go out like a new announcement. UxPlay needs no change for that.
- The decoder is `d3d11h264dec compliance=flexible`, and pictures do not wait for the sound ([decision 8](0008-low-delay.md)). MirrorHand asks GStreamer first whether it has this decoder. Without it, UxPlay would keep running and never show a picture.
- The receiver keeps its identity and its three ports, because the iPhone looks for it where it was the last time. The PIN is new at each start. The iPhone asks for it only at the first connection.
- UxPlay ends together with MirrorHand, even after a crash. Before that, MirrorHand sends it Ctrl+C, so that it says goodbye in the network. Otherwise the iPhone goes on offering the PC for up to 75 minutes.

## Consequences

- 60 pictures per second reach the shared memory. A reader gets the newest one in under 2 ms.
- The text of the whole screen is there 90 to 180 ms after the last picture, that of a strip after 6 to 15 ms.
- No window has to be open, and nothing on the desktop can cover the picture.
- From the header everybody knows whether an iPhone is connecting, does not answer or is locked. Without a sign of life for 3 s, the receiver counts as dead.
- Three patches for UxPlay are needed: `asleep.patch` tells when the iPhone gets locked, `qos.patch` lets its pictures go before other traffic ([decision 27](0027-pictures-before-other-traffic.md)), and `sockets.patch` lets the receiver announce itself on the right network card.

## Limits

- An iPhone that gets nothing at all of what goes to everybody in the Wi-Fi does not find the PC this way either. Whether the repeated announcement keeps the PC in the list of an iPhone is not tried on a device.
- Every program that runs in the same Windows session can read the shared memory, and so the picture of the iPhone.
- A picture that needs more than 16.8 MB does not fit and is left out.
- Without a graphics card that has the decoder, the usual one of GStreamer does the work. It holds back several pictures, and nobody has measured MirrorHand with it.
- iOS keeps protected content black. Some apps send a landscape picture of their own while they are mirrored.
