# 29. The iPhone as a screen of the PC, through Edge and Safari

Status: proposed, 2026-12-23. Tested on one PC with the page in Edge. Not yet tried on an iPhone or iPad.

## Context

The person wants to use an iPhone or iPad as an additional screen of the PC, switch between the two directions with one button, and install nothing on the iPhone.

Safari is the only way onto the iPhone without an app. MirrorHand has no certificate for an address in the home network, so the page comes over http. There Safari has WebRTC, but no wake lock and no `crypto.subtle`.

Windows gets an additional screen only from a driver, and installing one needs administrator rights. But it can record a single window, also when others cover it.

## Decision

- **WebRTC into a `<video>`.** It is encrypted, adapts to the Wi-Fi, uses the decoder in the chip and keeps the iPhone awake.
- **Microsoft Edge without a window sends.** It is on every Windows 11, records screens and covered windows, and encodes on the graphics card. Two pipes control it. That is about 200 lines and no new package. It runs with a priority above ordinary programs, so that a busy PC does not leave it waiting. The measurements are in [EXTEND.md](../EXTEND.md#delay).
- **H.264 first,** because the iPhone decodes it in its chip, and Edge encoded it on the graphics card of the test PC.
- **A window instead of a driver.** It takes the shape of the iPhone and gets its old place back. Screens of an installed driver are offered as well.
- **A key behind the `#` of the address** proves both sides to each other, because http cannot. The page brings its own SHA-256 for that.
- **The person confirms every new device, and turns the fingers on.** Ctrl+Alt+Esc ends everything.
- **Fingers become fingers,** through `InjectSyntheticPointerInput`. Then Windows does the scrolling and zooming.
- **No click that nobody made.** A doubtful finger is taken back by ending the artificial touch device. Measured on Windows 11: every other way, also the flag for cancelled fingers, ends in a click.
- **A lasting address for the Home Screen,** because only there an iPhone page gets the whole screen. It has a name of its own, «PC Screen»: the shortcut is called «MirrorHand», and both are opened by name. A confirmed device keeps its key for good, so the person can make MirrorHand forget all of them at once.
- **A QR code for everything that MirrorHand does not operate,** above all an iPad. `qr.py` knows one size only, which every address fits into. That is 70 lines instead of a package.
- The server of `share.py` is used again. `extend.py` adds its own page and four requests.

Considered and left out:

- GStreamer, which comes with MirrorHand anyway: the version of MSYS2 records whole screens only, and `webrtcbin` would need libnice, GnuTLS, srtp and sctp in addition.
- Windows.Graphics.Capture and Media Foundation in Rust: perhaps less delay, but recording, encoding, packets, encryption and the reaction to a weak Wi-Fi would all be our code.
- Pictures over WebSocket and WebCodecs: works in Safari over http today, although the standard does not allow it. The encryption would be ours. iOS 27 slows down scripts on http pages.
- Shipping a virtual display driver: a mistake there can leave the person with a black screen.
- MirrorHand as a wireless display that Windows extends to by itself (Miracast over the own network): no driver, a real second desktop. Whether Windows accepts a receiver on its own address is not known. It is described in the research, not tried.

## Consequences

- Edge needs up to 350 MB of memory while it runs.
- The tests start two programs of Edge without a window. They record a drawn page, never the screen, and need no network.
- While it is on, no AI may use the iPhone. Its touches would come back as touches on the PC, where they could approve its own questions. The program that uses `extend.py` sees to that.
- `extend.py` uses three names of `share.py` that begin with an underscore.
- The Windows app gets six calls and six states, listed in [EXTEND.md](../EXTEND.md#functions).

## Limits

- Somebody who can change the traffic in the Wi-Fi can change the page. Only https would help.
- Menus and tooltips that are windows of their own may be missing in the picture of a single window.
- Edge chooses a window by its title, the first one from the front. MirrorHand brings the right one to the front before, and ends with a message if Edge has chosen another one. A title without any letter from A to Z cannot be found.
- What only a device can tell is listed in [EXTEND.md](../EXTEND.md#what-only-a-device-can-tell).
