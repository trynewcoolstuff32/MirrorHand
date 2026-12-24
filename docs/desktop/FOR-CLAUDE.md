<!-- SPDX-License-Identifier: FSL-1.1-MIT -->
# Claude · MirrorHand desktop brief

When desktop implementation is requested, read [AGENTS.md](../../AGENTS.md), open the [seven full-size references](README.md) and follow the [Windows integration decisions](windows-phone-link.de.md). These are product targets for the free version. Preserve the working MCP setup.

1. **01–03 · First usable picture.** Start with the portrait AirPlay guide and first-use PIN. Transition into the live mirror. Offer “Nur spiegeln” before optional AssistiveTouch, Bluetooth input and AI. Keep the device window compact with the glass sidebar, native window controls, aligned rows and a single primary action. Skip dashboard cards.
2. **04 · The mirror is the daily workspace.** Keep the glass tab attached. Click or use the keyboard to toggle it, drag to reveal icons or labels, and use Esc to collapse. Remember width, flip sides near screen edges and resize the phone proportionally. Keep the drawer outside OCR and input coordinates. The tray offers Open, Pause and Disconnect from day one.
3. **05 · Windows integration.** Show only local files, preview before sharing, and let Windows choose the destination with the user. Keep “Smartphone-Link öffnen” optional. Never report device pairing or file delivery from a launcher result.
4. **06–07 · Skills.** Distinguish local execution with zero runtime model calls from explicit AI access. Validate the actual chat before typing. Bind a one-use approval to this session, recipient, exact draft and action. Recheck immediately before sending. Pause on uncertainty or a stale frame. Never retry an ambiguous send.

First acceptance check on Windows 11 with an iPhone: mirror without Phone Link, then add input without removing an existing pairing. Verify resizing and tray restore, cancellation of sharing, and refusal to send after a chat change. Record only step results and timings. Keep the three MCP tools and add tests with each behavior change.
