# SPDX-License-Identifier: FSL-1.1-MIT
"""A window of the studio in an invisible Edge, for the tests of its pages: real mouse, keyboard and touch input, what a screen
reader would find, a look at every text with its real background, and which lines of the page scripts have run."""

import atexit
import base64
import io
import json
import queue
import re
import socket
from unittest import mock

import numpy as np
import share_edge
from PIL import Image
from share_edge import Tab

KEYS = {"Enter": 13, "Tab": 9, "Escape": 27, "Space": 32, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40, "Home": 36, "End": 35,
        "PageUp": 33, "PageDown": 34, "Backspace": 8, "Delete": 46, "F4": 115}
HELD = {"alt": 1, "ctrl": 2, "shift": 8}
FEWER = ("--renderer-process-limit=1", "--disable-features=SpareRendererForSitePerProcess")  # processes: a busy PC needs seconds for each one

# Every text with its place and colour, and what is wrong with the layout.
TEXTS = r"""(() => {
  const wrong = [], texts = [], nodes = [], width = document.documentElement.clientWidth;
  const sheet = [...document.querySelectorAll("dialog:modal")].at(-1); // what is behind it is dark on purpose
  const seen = (node) => (!sheet || sheet.contains(node) || node.closest(".toasts")) &&
    node.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && !node.closest(".hidden, [inert], .gone");
  for (const node of document.querySelectorAll("body *")) {
    if (node.closest("svg, option, select > button") && !node.matches("selectedcontent") || !seen(node)) continue;
    const own = [...node.childNodes].filter((n) => n.nodeType === 3 && n.data.trim());
    const said = own.map((n) => n.data.trim()).join(" ").slice(0, 60), style = getComputedStyle(node);
    if (own.length && !["STYLE", "SCRIPT"].includes(node.tagName)) {
      const range = document.createRange();
      range.setStartBefore(own[0]);
      range.setEndAfter(own.at(-1));
      let box = range.getBoundingClientRect();
      if (!box.width) continue;
      if (style.overflowX !== "visible") {
        if (node.scrollWidth > node.clientWidth + 1) wrong.push(`cut off: ${said}`);
        const edge = node.getBoundingClientRect(), left = Math.max(box.left, edge.left), top = Math.max(box.top, edge.top);
        box = new DOMRect(left, top, Math.min(box.right, edge.right) - left, Math.min(box.bottom, edge.bottom) - top);
      }
      if (box.left < -1 || box.right > width + 1) wrong.push(`outside of the window: ${said}`);
      for (let up = node; up && up !== document.body && getComputedStyle(up).display !== "contents"; up = up.parentElement) {
        const around = up.getBoundingClientRect(), kind = getComputedStyle(up);
        if (up !== node && /auto|scroll/.test(kind.overflowY)) { // the rest of it can be scrolled into view
          const top = Math.max(box.top, around.top), bottom = Math.min(box.bottom, around.bottom);
          box = new DOMRect(box.left, top, box.width, Math.max(0, bottom - top));
          if (!box.height) break;
        }
        const fits = box.left > around.left - 1.5 && box.right < around.right + 1.5 && box.top > around.top - 5 && box.bottom < around.bottom + 5;
        if (kind.display !== "inline" && !fits) {
          wrong.push(`sticks out of ${up.tagName}.${up.className}: ${said}`);
          break;
        }
        if (kind.position === "absolute" || kind.position === "fixed") break;
      }
      if (!box.height) continue;
      const fades = (n) => n ? Number(getComputedStyle(n).opacity) * fades(n.parentElement) : 1;
      nodes.push(node);
      texts.push({ said, box: [box.left, box.top, box.right, box.bottom], colour: style.color, faded: fades(node), disabled: Boolean(node.closest(":disabled")),
        front: node.closest("dialog, .toasts, .side, .bar, .away")?.className ?? "" });
    }
    if (node.matches("button, a, select, input:not([type=radio]), .segmented label, .tiles label") && !node.closest("select > button")) {
      const box = node.getBoundingClientRect(), x = box.left + box.width / 2, y = box.top + box.height / 2;
      const hit = (dx, dy) => {
        const at = document.elementFromPoint(x + dx, y + dy);
        return !at || node === at || node.contains(at) || at.contains(node) && at.matches("label");
      };
      const name = node.innerText || node.ariaLabel || node.id || node.tagName;
      if (box.width < 43.5 && !(hit(-21, 0) && hit(21, 0))) wrong.push(`narrower than 44 px: ${name} ${box.width}`);
      if (box.height < 43.5 && !(hit(0, -21) && hit(0, 21))) wrong.push(`lower than 44 px: ${name} ${box.height}`);
    }
  }
  if (document.documentElement.scrollWidth > innerWidth) wrong.push("can be scrolled sideways");
  for (const [i, a] of texts.entries()) for (const [j, b] of texts.entries()) {
    if (j <= i || nodes[i].contains(nodes[j])) continue; // a word with its own look inside of a line
    const wide = Math.min(a.box[2], b.box[2]) - Math.max(a.box[0], b.box[0]), high = Math.min(a.box[3], b.box[3]) - Math.max(a.box[1], b.box[1]);
    if (a.front === b.front && wide > 2 && high > 5) wrong.push(`on top of each other: ${a.said} / ${b.said}`);
  }
  return { texts, wrong };
})()"""
SEEN = """{
  Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => (window.copied = text) } }); // the real one belongs to the person
  window.seen = [];
  const note = (...what) => seen.push([Math.round(performance.now()), "ms", ...what].join(" ")) > 40 && seen.shift();
  for (const type of ["pointerdown", "pointerup", "click", "change", "keydown", "resize", "visibilitychange"])
    addEventListener(type, (e) => note(type, e.target.className || e.target.nodeName || "window", e.key ?? "", e.clientX ?? "", e.clientY ?? ""), true);
  const changed = ({ target, attributeName: a }) => (a || target.id === "main") && note(target.nodeName, a ? `${a}=${target.getAttribute(a)}` : "is new");
  new MutationObserver((all) => all.forEach(changed)).observe(document, { subtree: true, childList: true, attributeFilter: ["inert", "data-link"] });
}"""
BARE = "*, ::before, ::after, ::placeholder { color: transparent !important; transition: none !important; animation-play-state: paused !important; }"


def light(colour):
    """Relative luminance as in WCAG, for one colour or a picture full of them."""
    c = np.asarray(colour, float) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) @ [0.2126, 0.7152, 0.0722]


class Window(Tab):
    used = {}  # script: for each of its characters whether it has run, in all windows together
    changed = ()  # scripts that a test has replaced
    free = []  # windows that the next test can have: a new one means several new processes, and a busy PC needs seconds for them

    def __init__(self, edge):
        super().__init__(edge)
        self.call("Emulation.setTouchEmulationEnabled", enabled=False)
        self.call("Emulation.setFocusEmulationEnabled", enabled=True)  # several windows can have the focus at once
        self.call("Page.addScriptToEvaluateOnNewDocument", source=SEEN)
        self.call("Profiler.enable")
        self.call("Profiler.startPreciseCoverage", callCount=False, detailed=True)

    @classmethod
    def browser(cls, attempts=5):
        """Edge with a first window. Its helper processes begin with low priority, and if other programs keep all cores busy just then, they
        may never get a turn. Such an Edge answers nothing for the rest of its life, so another one takes its place."""
        cls.free.clear()  # they belong to the Edge of another file
        while True:
            with mock.patch.object(share_edge, "FLAGS", (*share_edge.FLAGS, *FEWER)):
                edge = share_edge.Edge()
            attempts -= 1
            try:
                window = cls(edge)
                with socket.socket() as nobody:
                    nobody.bind(("127.0.0.1", 0))
                    window.go(f"http://127.0.0.1:{nobody.getsockname()[1]}/")  # fails, but only the helper for the network knows that
                window.leave()
                return edge
            except queue.Empty:
                edge.process.kill()
                atexit.register(edge.remove)
                if not attempts:
                    raise

    @classmethod
    def open(cls, edge, dark=False, width=1160, height=820):
        w = cls.free.pop() if cls.free else cls(edge)
        w.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}])
        w.size(width, height)
        return w

    def size(self, width, height, scale=1):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=False)

    def until(self, code, seconds=30.0):  # so long only while other programs keep the PC busy
        try:
            return super().until(code, seconds)
        except AssertionError as e:
            events = self.quiet("window.seen") or ()
            raise AssertionError("\n".join((str(e), "", f"The last events of the page {self.quiet('location.href')}:", *events))) from None

    # Input as from a person

    def spot(self, target):
        """Middle of an element that a person could hit. target: a CSS selector, or a text that a control shows."""
        found = self.until(f"""(() => {{
          const wanted = {json.dumps(target)}, dialog = [...document.querySelectorAll("dialog[open]")].at(-1) ?? document;
          let node = null;
          try {{ node = dialog.querySelector(wanted); }} catch {{}}
          const names = (n) => [n.innerText?.trim(), n.ariaLabel, n.querySelector(".title, strong")?.innerText];
          node ??= [...dialog.querySelectorAll("button, a, label, option")].find((n) => names(n).includes(wanted) && n.checkVisibility());
          if (!node) return null;
          const moves = (n) => n.getAnimations().some((a) => a.playState === "running" && a.effect.getComputedTiming().iterations !== Infinity);
          // A page that slides in would leave the pointer beside its button
          for (let up = node.parentElement; up; up = up.parentElement) if (moves(up)) return null;
          node.scrollIntoView({{ block: node.matches("option") ? "nearest" : "center", behavior: "instant" }}); // an open menu would move with the page
          const box = node.getBoundingClientRect(), x = box.left + box.width / 2, y = box.top + box.height / 2, at = document.elementFromPoint(x, y);
          return box.width && node.contains(at) ? [x, y] : null; // while the page is inert, one of its parents would be there, and the click would be lost
        }})()""")
        return found

    def click(self, target):
        x, y = self.spot(target)
        self.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for kind in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def touch(self, target):
        self.tap(*self.spot(target))

    def tap(self, x, y):
        self.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        self.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def key(self, name, *held, times=1):
        *words, last = name.split("+")
        code = KEYS.get(last) or ord(last.upper())
        text = {"Enter": "\r", "Space": " "}.get(last, last if len(last) == 1 and not words else "")
        more = {"modifiers": sum(HELD[w] for w in words), "windowsVirtualKeyCode": code, "key": " " if last == "Space" else last,
                "code": last if len(last) > 1 else f"Key{last.upper()}" if last.isalpha() else f"Digit{last}"}
        for _ in range(times):
            self.call("Input.dispatchKeyEvent", type="keyDown", text=text, **more)
            self.call("Input.dispatchKeyEvent", type="keyUp", **more)

    def type(self, text):
        self.call("Input.insertText", text=text)

    # What a person gets

    def shot(self, path=None, whole=False):
        data = base64.b64decode(self.call("Page.captureScreenshot", format="png", captureBeyondViewport=whole)["data"])
        if path:
            path.write_bytes(data)
        return Image.open(io.BytesIO(data)).convert("RGB")

    def texts(self):
        """Every text and what is wrong with its place, once nothing moves any more."""
        self.js("""document.getAnimations().filter((a) => a.timeline === document.timeline && a.effect.getComputedTiming().iterations !== Infinity)
          .forEach((a) => a.finish())""")
        self.js("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
        return self.js(TEXTS)

    def bare(self):
        """A picture of the page without its texts."""
        self.js(f"document.adoptedStyleSheets = [new CSSStyleSheet()]; document.adoptedStyleSheets[0].replaceSync({json.dumps(BARE)})")
        self.js("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
        picture = np.asarray(self.shot())
        self.js("document.adoptedStyleSheets = []")
        return picture

    def flaws(self, width, height=2400):
        """Texts that are cut off, hard to read or on top of each other, and controls that are too small for a finger."""
        self.size(width, height)
        found = self.texts()
        for _ in range(5):  # if the page changes in between, the texts do not belong to the picture
            picture, before, found = self.bare(), found, self.texts()
            if found == before:
                break
        wrong = set(found["wrong"])
        for t in found["texts"]:
            left, top, right, bottom = (max(0, round(v)) for v in t["box"])
            back = picture[top:bottom, left:right].reshape(-1, 3)
            if t["disabled"] or not len(back):
                continue
            *rgb, alpha = [float(v) for v in re.findall(r"[\d.]+", t["colour"])] + ([1.0] if t["colour"].count(",") == 2 else [])
            alpha *= t["faded"]
            ink = np.array(rgb[:3]) * alpha + back * (1 - alpha)
            a, b = light(ink), light(back)
            contrast = np.percentile((np.maximum(a, b) + 0.05) / (np.minimum(a, b) + 0.05), 5)  # a border at the edge does not count
            if contrast < 4.5:
                wrong.add(f"contrast {contrast:.1f}: {t['said']}")
        return sorted(wrong)

    def tree(self):
        """What a screen reader finds: (role, name) of everything that is not ignored."""
        nodes = self.call("Accessibility.getFullAXTree")["nodes"]
        return [(n["role"]["value"], n.get("name", {}).get("value", "").strip()) for n in nodes if not n.get("ignored") and "role" in n]

    # Which lines have run

    def leave(self):
        """Notes what has run, and forgets everything else about this visit. Returns the mistakes that the console shows."""
        for script in self.call("Profiler.takePreciseCoverage")["result"]:
            name = script["url"].partition("/studio/")[2]
            if name.endswith(".js") and name not in self.changed:
                ranges = [(r["startOffset"], r["endOffset"], r["count"] > 0) for function in script["functions"] for r in function["ranges"]]
                before = self.used.get(name, np.zeros(0, bool))
                # Not every report reaches the end of the script. Then one array was shorter, and every later test of the file failed here
                ran = np.zeros(max(len(before), *(end for _, end, _ in ranges)), bool)
                for start, end, yes in sorted(ranges, key=lambda r: r[0] - r[1]):  # the smallest range has the last word
                    ran[start:end] = yes
                # Visit by visit: the browser leaves out a branch that ran as often as what is around it
                ran[:len(before)] |= before
                self.used[name] = ran
        errors = self.errors()
        self.quiet("sessionStorage.clear()")
        self.go("about:blank")
        self.until("location.href === 'about:blank'")
        self.call("Network.clearBrowserCookies")
        self.call("Page.resetNavigationHistory")
        self.edge.events[:] = [e for e in self.edge.events if e.get("sessionId") != self.session]
        self.free.append(self)
        return errors

    @classmethod
    def missed(cls, name, source):
        """Numbers of the lines in which something has never run, and the share of the others in percent."""
        ran, used = np.zeros(len(source), bool), cls.used.get(name, ())
        ran[:len(used)] = used
        missed, at, lines = [], 0, source.split("\n")
        for n, line in enumerate(lines, 1):
            if any(c not in " \t})];,\r" and not ran[at + i] for i, c in enumerate(line)):
                missed.append(n)
            at += len(line) + 1
        return missed, 100 * (1 - len(missed) / len(lines))
