# SPDX-License-Identifier: FSL-1.1-MIT
"""Try the extra screen on a real iPhone or iPad, without the rest of MirrorHand.

    python tests/extend_try.py clock               a small window of its own, with the time in it. Fingers draw red dots there
    python tests/extend_try.py desktop --clock     the whole screen. The fingers on the device use this PC

It prints the address to open in Safari, in a terminal also as a QR code for the camera of the device. Then every change, and every two
seconds what the device measures. Ctrl+Alt+Esc ends it.
While it runs it takes commands, one per line: control, watch, show <source>, sources, stop.

With «clock» or --clock a window shows the time as black and white fields, and the page reads it from the picture it has just
got. «late» is the time in ms from the desktop of this PC to the picture on the device. Its way to the glass comes on top.
«click» is where Windows has clicked in that window, in pixels from its corner.
"""

import argparse
import contextlib
import ctypes
import json
import re
import sys
import tempfile
import threading
import time
import tkinter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import desktop, extend
from mirrorhand.model import PhoneError

FIELD, EDGE = 24, 20  # pixels per field, and up to the first one. Two rows of 12
# The clocks of both sides are compared through the encrypted connection. Of all answers the quickest one is the most exact
READER = """
let best = Infinity, ahead = 0, wide = 0;
const ms = [], heard = new WeakSet(), board = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
board.canvas.width = 288; board.canvas.height = 48;
setInterval(() => {
  if (channel?.readyState !== "open") return;
  if (!heard.has(channel)) {
    heard.add(channel);
    channel.addEventListener("message", ({ data }) => {
      const [kind, asked, there, now] = JSON.parse(data), trip = performance.now() - asked;
      if (kind !== "time") return;
      wide = now;
      if (trip < best) { best = trip; ahead = there + trip / 2 - performance.now(); }
    });
  }
  send("time", performance.now());
}, 400);
function read() {
  video.requestVideoFrameCallback(read);
  const now = performance.now() + ahead, by = video.videoWidth / wide;
  if (!wide) return;
  board.drawImage(video, CLOCK[0] * by, CLOCK[1] * by, 288 * by, 48 * by, 0, 0, 288, 48);
  const dots = board.getImageData(0, 0, 288, 48).data;
  let code = 0;
  for (let i = 0; i < 24; i++) if (dots[((i / 12 | 0) * 24 + 12) * 1152 + (i % 12 * 24 + 12) * 4] > 128) code |= 1 << i;
  let shown = code;
  for (let k = code >> 1; k; k >>= 1) shown ^= k;
  const late = (Math.round(now) % 2 ** 24) - shown;
  if (late > -100 && late < 5000) ms.push(late);
}
video.requestVideoFrameCallback(read);
setInterval(async () => {
  if (peer?.connectionState !== "connected") return;
  const all = [...(await peer.getStats()).values()], v = all.find(s => s.type === "inbound-rtp" && s.kind === "video") || {};
  const way = all.find(s => s.type === "candidate-pair" && s.nominated) || {}, sorted = ms.splice(0).sort((a, b) => a - b);
  send("stats", { fps: v.framesPerSecond || 0, width: video.videoWidth, height: video.videoHeight, dropped: v.framesDropped || 0, lost: v.packetsLost || 0,
    freezes: v.freezeCount || 0, waits: 1000 * v.jitterBufferDelay / v.jitterBufferEmittedCount || 0, trip: 1000 * way.currentRoundTripTime || 0,
    late: sorted[sorted.length >> 1] ?? -1, latest: sorted[Math.floor(sorted.length * .95)] ?? -1, read: sorted.length });
}, 2000);
"""


def draw(code):
    """Two rows of squares in each line of the terminal. Its ground is dark, so the light ones are drawn."""
    edge = ["0" * (len(code) + 8)] * 4
    lines = [*edge, *(f"0000{line}0000" for line in code), *edge, "1" * (len(code) + 8)]
    for above, below in zip(lines[::2], lines[1::2], strict=True):
        print("".join({"00": "█", "01": "▀", "10": "▄", "11": " "}[a + b] for a, b in zip(above, below, strict=True)))


def clock():
    """A window that shows the time in ms. Gray code: from one ms to the next only one field changes, so a picture in between still makes sense.
    -> the window, and where its first field is"""
    root = tkinter.Tk()
    root.title("MirrorHand clock")
    root.geometry("900x420+120+120")
    root.attributes("-topmost", True)
    canvas = tkinter.Canvas(root, highlightthickness=0, bg="#808080")
    canvas.pack(fill="both", expand=True)
    corners = [(EDGE + i % 12 * FIELD, EDGE + i // 12 * FIELD) for i in range(24)]
    fields = [canvas.create_rectangle(x, y, x + FIELD, y + FIELD, width=0) for x, y in corners]
    canvas.create_text(EDGE, 90, anchor="nw", text="The quick brown fox jumps over the lazy dog. 0123456789 äöü", font=("Segoe UI", -16), fill="white")

    def tick():
        now = int(time.time() * 1000) % 2**24
        for i, field in enumerate(fields):
            canvas.itemconfig(field, fill="white" if (now ^ now >> 1) >> i & 1 else "black")
        root.after(4, tick)

    def dot(event):
        canvas.create_oval(event.x - 7, event.y - 7, event.x + 7, event.y + 7, fill="red", width=0)

    def click(event):
        dot(event)
        left, top, *_ = desktop.area(desktop.find(f"window:{int(root.wm_frame(), 16)}"))
        print(json.dumps({"click": [event.x_root - left, event.y_root - top], "right": event.num == 3}), flush=True)

    for what, function in ("<Button-1>", click), ("<Button-3>", click), ("<B1-Motion>", dot):
        canvas.bind(what, function)
    tick()
    root.update()
    return root, canvas.winfo_rootx() + EDGE, canvas.winfo_rooty() + EDGE


def with_reader(corner):
    """The page, with what reads the clock."""
    page = Path(tempfile.mkdtemp(prefix="mirrorhand-try-")) / "extend.html"
    more = f'<script nonce="{{nonce}}">const CLOCK = {json.dumps(corner)};{READER}</script>\n</body>'
    page.write_text(extend.PAGE.read_text("utf-8").replace("</body>", more), "utf-8")
    extend.PAGE = page


class Session(extend.Session):
    """Also answers what time it is here, and prints what the page measures."""

    def heard(self, text, hands):
        kind, *values = json.loads(text)
        if kind == "time":
            with contextlib.suppress(PhoneError):
                self._cast.say(["time", values[0], time.time() * 1000, desktop.area(self.source)[2]])
        elif kind == "stats":
            print(json.dumps({name: round(value, 1) for name, value in values[0].items()}), flush=True)
        else:
            super().heard(text, hands)

    def connect(self, number, offer, proof, address):
        if not self.guest:
            print("the device offers:", *sorted(set(re.findall(r"H26\d|VP\d|AV1|profile-level-id=\w+|playout-delay", offer))), flush=True)
        return super().connect(number, offer, proof, address)


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("source", nargs="?", default="clock", help="clock, desktop, extra, or an id from the command «sources»")
    options.add_argument("--clock", action="store_true", help="shows the window with the time")
    options.add_argument("--watch", action="store_true", help="the device cannot use this PC")
    options.add_argument("--seconds", type=float, default=900, help="ends after that time")
    options.add_argument("--host", help="the address of this PC in the Wi-Fi, if it has several")
    given = options.parse_args()
    desktop.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # otherwise Windows enlarges the window with the time, and blurs it
    extend.Session = Session
    over, source, root = threading.Event(), given.source, None
    if given.clock or source == "clock":
        root, x, y = clock()  # in this thread, which stays with it until the end
        source = f"window:{int(root.wm_frame(), 16)}" if source == "clock" else source
        left, top, *_ = desktop.area(desktop.find(source))
        with_reader([x - left, y - top])

    def changed(state):
        address, code = state.pop("address"), state.pop("code")
        if address:
            if sys.stdout.isatty():
                draw(code)
            print("OPEN IN SAFARI:", address, flush=True)
        print(json.dumps(state), flush=True)
        if state["step"] == "asks":
            screen.allow(control=not given.watch)
        elif state["step"] == "off":
            over.set()

    screen = extend.Extend(None, changed, host=given.host)

    def start():
        try:
            screen.start(source, by_hand=True)
        except PhoneError as e:
            print(e, flush=True)
            over.set()

    def commands():
        with contextlib.suppress(ValueError, OSError):
            for line in sys.stdin:
                word, _, rest = line.strip().partition(" ")
                try:
                    if word in ("control", "watch"):
                        screen.control(word == "control")
                    elif word == "show":
                        screen.start(rest)
                    elif word == "sources":
                        print(json.dumps(screen.sources(), ensure_ascii=False), flush=True)
                    elif word == "stop":
                        screen.stop()
                except PhoneError as e:
                    print(e, flush=True)

    for work in start, commands:
        threading.Thread(target=work, daemon=True).start()
    end = time.monotonic() + given.seconds
    while not over.is_set() and time.monotonic() < end:
        if root:
            root.update()
        time.sleep(0.002 if root else 0.1)
    screen.stop()
    if root:
        root.destroy()
    time.sleep(4)  # for the page to hear that it is over, and for Edge to end


if __name__ == "__main__":
    main()
