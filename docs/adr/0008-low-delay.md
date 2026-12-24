# 8. Low delay

Status: accepted, 2026-12-22. Version 2 keeps both parts: the decoder in `mirrorhand/airplay.py`, the request in `mirrorhand/bluetooth.py`. [Decision 10](0010-pictures-over-a-pipe.md) and [decision 9](0009-touch-screen-and-keyboard.md) have the measurements since then.

## Context

With UxPlay's defaults, a pointer move shows in the mirror window after 516 ms (median of 12 moves, iPhone 14 Plus, iOS 26). [IceScreen Touch](https://github.com/shinplaster/IceScreenTouch) (MIT) found two causes. The decoder holds back several pictures, 255 ms instead of 60 ms. The iPhone lets the PC skip four Bluetooth slots, so a report waits up to 75 ms.

## Decision

- MirrorHand starts UxPlay with `-vsync no` and the decoder `d3d11h264dec compliance=flexible`.
- It asks GStreamer first whether this decoder exists. UxPlay does not stop when a decoder is missing. It keeps running and never shows a picture.
- MirrorHand asks Windows 11 for a short connection interval once the iPhone listens to the keyboard. The log says if Windows refused.

## Consequences

- Picture and sound may drift apart in videos, because pictures no longer wait for the sound.
- Where the request takes effect, it probably costs some of the iPhone's battery. Not measured.

## Limits

- PCs without the decoder keep the slower default.
- Windows 10 does not know the request for a short interval.
- On our PC (Windows 11, Realtek adapter) Windows grants the request, but the values stay at 15 ms and four skipped slots, even 7 s later. IceScreen Touch saw the skipped slots drop to zero. The request stays, because it costs nothing and may help on other adapters.
