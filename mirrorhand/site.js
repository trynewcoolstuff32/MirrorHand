// SPDX-License-Identifier: FSL-1.1-MIT
// Runs in every tested page before its own scripts, finds display errors and tells mirrorhand/site.py where everything is.
// The page must not notice it: the script tag is gone before the page looks, the document stays as it is, and what has to
// be wrapped (console.error, fetch and so on) passes everything on. The PC appends the settings: {room, scheme, test, calm}.
(setup => {
  "use strict";
  document.currentScript?.remove();
  const MARK = Symbol.for("mirrorhand");
  if (window[MARK]) return; // some frameworks fetch the next page themselves and run its scripts in the old one

  // The page may replace any of these later.
  const { JSON, Map, Promise, Proxy, Reflect, Set, WebSocket, performance, requestAnimationFrame, setTimeout } = window;
  const pause = ms => new Promise(done => setTimeout(done, ms));
  const memo = make => {
    const known = new Map();
    return key => (known.has(key) || known.set(key, make(key)), known.get(key));
  };
  const short = (value, most = 60) => { // a text of the page; it cannot end the quotation marks that the report puts around it
    const text = String(value ?? "").replace(/\s+/g, " ").replace(/«/g, "‹").replace(/»/g, "›").trim();
    return text.length > most ? text.slice(0, most - 1) + "…" : text;
  };

  // ---- What goes wrong while the page runs

  const problems = [];
  const waiting = new Set(); // requests without an answer yet
  let note = (kind, detail, selector = "") => {
    const known = problems.find(p => p.kind === kind && p.detail === detail);
    if (known) known.count++;
    else if (problems.length < 50) problems.push({ kind, detail: short(detail, 300), selector, count: 1 });
  };
  Object.defineProperty(window, MARK, { value: { note: (...problem) => note(...problem) } });
  const framed = window !== window.top;
  if (framed) { // a frame only reports its problems, to the page around it
    try {
      note = window.top[MARK].note;
    } catch {
      note = () => {}; // sandboxed, or in a page of another server
    }
  }

  const full = address => {
    try {
      return new URL(address, document.baseURI).href;
    } catch {
      return String(address);
    }
  };
  const decoded = text => {
    try {
      return decodeURIComponent(text);
    } catch {
      return text; // a «%» that only means a «%»
    }
  };
  const thing = value => {
    if (value instanceof Element) return selector(value);
    if (value?.stack) {
      const at = [...String(value.stack).matchAll(/(https?:\/\/[^\s)@]+?):(\d+):\d+/g)].find(place => !place[1].includes(setup.room));
      return `${value}${at ? ` (${at[1]}:${at[2]})` : ""}`;
    }
    if (typeof value !== "object" || !value) return String(value);
    try {
      return JSON.stringify(value);
    } catch {
      return Object.prototype.toString.call(value);
    }
  };
  const sentence = args => {
    const rest = [...args], first = typeof rest[0] === "string" ? rest.shift() : "";
    const text = first.replace(/%([sdifoOc])/g, (all, how) => (rest.length ? (how === "c" ? (rest.shift(), "") : thing(rest.shift())) : all));
    return [text, ...rest.map(thing)].join(" ");
  };
  const wrap = (owner, name, apply) => {
    if (typeof owner?.[name] === "function") owner[name] = new Proxy(owner[name], { apply });
  };
  const lost = (address, why) => note("request", `${full(address)}: ${why || "no answer"}`);
  // The PC sees the answers of the development server itself, but not those of other servers.
  const refused = (address, status) => status >= 400 && !address.startsWith(location.origin + "/") && lost(address, `status ${status}`);

  wrap(console, "error", (native, self, args) => {
    try {
      note("error", sentence(args));
    } catch {
      note("error", "console.error with something that cannot be printed");
    }
    return Reflect.apply(native, self, args);
  });
  wrap(window, "fetch", (native, self, args) => {
    const mark = {};
    waiting.add(mark);
    return Reflect.apply(native, self, args).then(
      answer => {
        waiting.delete(mark);
        refused(answer.url, answer.status);
        return answer;
      },
      error => {
        waiting.delete(mark);
        if (error?.name !== "AbortError") lost(args[0]?.url || args[0], error?.message);
        throw error;
      });
  });
  const calls = new WeakMap();
  wrap(window.XMLHttpRequest?.prototype, "open", (native, self, args) => {
    const result = Reflect.apply(native, self, args);
    if (!calls.has(self)) {
      self.addEventListener("loadstart", () => waiting.add(self));
      self.addEventListener("error", () => lost(calls.get(self)));
      self.addEventListener("loadend", () => {
        waiting.delete(self);
        refused(calls.get(self), self.status);
      });
    }
    calls.set(self, full(args[1]));
    return result;
  });
  addEventListener("error", event => {
    const el = event.target;
    if (el instanceof Element) {
      if (el.localName !== "img") note("request", `${full(el.src || el.href?.baseVal || el.href || el.data)}: did not load`, selector(el)); // the survey looks at images
    } else if (event.message && !event.message.startsWith("ResizeObserver loop")) { // the browser only says that it needs one more frame
      note("error", event.filename ? `${event.message} (${event.filename}:${event.lineno})` : `${event.message} (in a script of another server)`);
    }
  }, true);
  addEventListener("unhandledrejection", event => note("error", `not caught: ${thing(event.reason)}`));
  addEventListener("securitypolicyviolation", event => {
    if (event.disposition === "enforce" && !event.blockedURI.includes(setup.room)) {
      note("error", `the page's Content-Security-Policy blocks ${event.blockedURI || "something"} (${event.effectiveDirective})`);
    }
  });

  if (setup.test) { // nobody is there to close a dialog; «no» is the harmless answer
    const answers = { alert: undefined, confirm: false, prompt: null, print: undefined, open: null };
    for (const [name, answer] of Object.entries(answers)) {
      wrap(window, name, (native, self, args) => (note("dialog", `${name}(${short(args[0] ?? "")})`), answer));
    }
    addEventListener("beforeunload", event => event.stopImmediatePropagation(), true);
  }

  // ---- Light or dark, whatever the iPhone is set to

  const acting = !!setup.scheme && !matchMedia(`(prefers-color-scheme: ${setup.scheme})`).matches;
  const swapped = text => text.replace(/\(\s*prefers-color-scheme\s*:\s*(light|dark)\s*\)/gi,
    (_, which) => (which.toLowerCase() === setup.scheme ? "(min-width: 0px)" : "(max-width: 0px)"));

  function repaint(sheet) {
    let rules;
    try {
      rules = sheet.cssRules;
    } catch {
      return; // a style sheet of another server cannot be read
    }
    for (const rule of rules || []) {
      if (/prefers-color-scheme/i.test(rule.media?.mediaText)) rule.media.mediaText = swapped(rule.media.mediaText);
      if (rule.styleSheet) repaint(rule.styleSheet);
      else if (rule.cssRules) repaint(rule);
    }
  }
  function paint() {
    const roots = [document];
    for (const node of nodes(document)) if (node.shadowRoot) roots.push(node.shadowRoot);
    for (const root of roots) {
      for (const el of root.querySelectorAll("[media*=prefers-color-scheme i]")) el.setAttribute("media", swapped(el.getAttribute("media")));
      for (const sheet of [...root.styleSheets, ...(root.adoptedStyleSheets || [])]) repaint(sheet);
    }
    const html = document.documentElement, offered = getComputedStyle(html).colorScheme + document.querySelector("meta[name=color-scheme]")?.content;
    if (offered.includes(setup.scheme)) html.style.setProperty("color-scheme", setup.scheme, "important");
  }
  if (acting) {
    wrap(window, "matchMedia", (native, self, [query]) => Reflect.apply(native, self, [swapped(String(query))]));
    new MutationObserver(changes => {
      if (changes.some(c => [...c.addedNodes].some(n => /^(link|style|source|meta)$/i.test(n.nodeName)))) paint();
    }).observe(document, { childList: true, subtree: true });
    addEventListener("load", paint, true); // style sheets arrive after their tags
  }

  // ---- Finding and naming elements

  const CONTROLS = "a[href],button,input:not([type=hidden]),select,textarea,summary,[contenteditable=''],[contenteditable=true],[onclick]," +
    "[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],[role=combobox],[role=textbox]";
  const AREAS = Object.entries({
    navigation: "nav,[role=navigation],div.nav,div.navbar,div#nav,div.menu,div#menu",
    dialog: "dialog,[role=dialog],[role=alertdialog],[aria-modal=true]",
    form: "form,[role=search]",
    footer: "footer:not(article *,section *),[role=contentinfo],div.footer,div#footer",
    header: "header:not(article *,section *),[role=banner],div.header,div#header",
  });
  const up = el => el.assignedSlot || el.parentElement || el.getRootNode().host || null;
  const inside = (outer, el) => {
    while (el && el !== outer) el = up(el);
    return !!el;
  };
  function* nodes(root) { // elements and texts, also inside open shadow roots
    const walker = document.createTreeWalker(root, 5);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      yield node;
      if (node.shadowRoot) yield* nodes(node.shadowRoot);
    }
  }
  const landmark = el => {
    for (; el; el = up(el)) for (const [name, pattern] of AREAS) if (el.matches(pattern)) return [name, el];
    return ["content", null];
  };
  const area = el => landmark(el)[0];
  const tag = el => CSS.escape(el.localName);
  const simple = el => tag(el) + [...el.classList].slice(0, 2).map(c => "." + CSS.escape(c)).join("");

  function selector(el) { // the shortest path that fits only this element; « >>> » enters a shadow root
    const root = el.getRootNode();
    const only = text => root.querySelectorAll(text).length === 1;
    let path = "";
    for (let at = el; at; at = at.parentElement) {
      const attribute = ["name", "href", "src"].find(a => /^[^\n\r\f>]{1,59}$/.test(at.getAttribute(a) ?? ""));
      const ways = [
        /^[a-z][a-z_-]*\d{0,2}$/i.test(at.id) && "#" + at.id, // others are often made up anew with every load
        at.classList.length && simple(at),
        attribute && `${tag(at)}[${attribute}="${at.getAttribute(attribute).replace(/["\\]/g, "\\$&")}"]`,
        tag(at),
      ];
      const way = ways.find(w => w && only(w + path));
      if (way) {
        path = way + path;
        break;
      }
      const twins = [...(at.parentNode?.children || [])].filter(c => c.localName === at.localName);
      path = ` > ${tag(at)}${twins.length > 1 ? `:nth-of-type(${twins.indexOf(at) + 1})` : ""}${path}`;
    }
    path = path.replace(/^ > /, "");
    return root.host ? `${selector(root.host)} >>> ${path}` : path;
  }
  const find = path => path.split(" >>> ").reduce((root, part) => (root?.shadowRoot || root)?.querySelector(part), document);

  function name(el) {
    const by = el.getAttribute("aria-labelledby"), around = [...(el.labels?.[0]?.childNodes || [])].filter(part => !part.contains(el));
    const inner = el.querySelector("img[alt],[aria-label],svg title");
    return short(el.getAttribute("aria-label") || (by && document.getElementById(by.split(" ")[0])?.textContent) || around.map(part => part.textContent).join(" ").trim() ||
      (/^(submit|button|reset)$/.test(el.type) && el.value) || (kind(el) !== "field" && el.innerText) || el.alt || el.placeholder || el.title ||
      inner?.getAttribute("alt") || inner?.getAttribute("aria-label") || inner?.textContent || el.name || "");
  }
  const called = el => (name(el) ? `«${name(el)}» ` : "");
  function kind(el) {
    const role = el.getAttribute("role");
    if (/^(checkbox|radio)$/.test(el.type) || /^(checkbox|radio|switch)$/.test(role)) return "switch";
    const typed = el.localName === "input" && !/^(button|submit|reset|image)$/.test(el.type);
    return typed || el.matches("textarea,select,[contenteditable],[role=textbox],[role=combobox]") ? "field" : "button";
  }
  function state(el) {
    if (kind(el) === "switch") return el.checked ?? el.getAttribute("aria-checked") === "true" ? "on" : "off";
    return el.matches("[aria-selected=true],[aria-current]:not([aria-current=false])") ? "selected" : "";
  }

  // ---- Where the page is, and how to move in it

  const ground = () => document.scrollingElement || document.documentElement; // without a doctype, there may be no such element
  const locked = way => { // can no finger move the page in this direction?
    const styles = [document.documentElement, document.body].map(el => el && getComputedStyle(el)[way]);
    return /hidden|clip/.test(styles[0] === "visible" ? styles[1] : styles[0]);
  };
  function mover() { // what a finger moves: the page itself or, in many web apps, one large element in it
    const page = ground();
    if (page.scrollHeight > page.clientHeight + 1 && !locked("overflowY")) return page;
    let best = null, most = innerWidth * innerHeight * 0.4;
    for (const el of document.querySelectorAll("body *")) {
      const size = el.clientWidth * el.clientHeight;
      if (size > most && el.scrollHeight > el.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(el).overflowY)) [best, most] = [el, size];
    }
    return best;
  }
  function view() {
    const v = window.visualViewport, m = mover();
    return {
      url: location.href, title: short(document.title), left: v.offsetLeft, top: v.offsetTop, width: v.width, height: v.height,
      scroll: m ? m.scrollTop : 0, most: m ? m.scrollHeight - m.clientHeight : 0,
    };
  }
  const moves = animation => animation.playState === "running" && Number.isFinite(animation.effect?.getComputedTiming().endTime); // and it will end
  let restless = false; // a page with a running clock never holds still
  async function settle(limit = 5000) {
    const span = restless ? 800 : limit;
    let last = performance.now(), end = last + span;
    const watcher = new MutationObserver(() => (last = performance.now()));
    watcher.observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
    const busy = () => document.readyState !== "complete" || waiting.size || performance.now() - last < setup.calm || document.getAnimations?.().some(moves);
    while (busy() && performance.now() < end) {
      // Some development servers build the parts of a page only when it asks for them. 20 s after its start, the page has had its chance.
      if (document.readyState !== "complete" && performance.now() < 20000) end = performance.now() + span;
      await pause(30);
    }
    watcher.disconnect();
    restless = busy();
    await Promise.race([new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))), pause(200)]);
  }

  // ---- The survey: everything that can be seen to be wrong

  const mix = (over, under) => over.slice(0, 3).map((c, i) => c * over[3] + under[i] * (1 - over[3])).concat(1);
  const light = color => {
    const [r, g, b] = color.map(c => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const pen = memo(() => Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true }));
  const rgba = memo(text => {
    const m = /^rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)$/.exec(text);
    if (m) return [+m[1], +m[2], +m[3], +(m[4] ?? 1)];
    pen().clearRect(0, 0, 1, 1);
    pen().fillStyle = text; // oklch() and the like
    pen().fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pen().getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  });

  function survey() {
    if (acting) paint();
    const W = document.documentElement.clientWidth, H = innerHeight, found = new Map(), areas = [];
    const moving = mover(), start = moving?.scrollTop ?? 0, range = document.createRange();
    const upright = screen.width < screen.height === matchMedia("(orientation: portrait)").matches; // Safari always gives the size of the upright iPhone
    const glass = upright ? screen.width : screen.height, fits = W <= glass + 1; // otherwise, sizes in the page say nothing about sizes on the screen
    const sideways = ground().scrollWidth > W + 1 && !locked("overflowX");

    const style = memo(el => getComputedStyle(el));
    const visible = memo(el => (el.checkVisibility?.({ checkOpacity: true, checkVisibilityCSS: true, opacityProperty: true, visibilityProperty: true }) ?? true) &&
      style(el).visibility === "visible");
    const pinned = memo(el => !!el && el !== moving && (/fixed|sticky/.test(style(el).position) || pinned(up(el))));
    const slides = memo(el => !!el && (/carousel|slider|swiper|marquee|ticker/i.test(el.getAttribute("class")) ||
      (style(el).transform !== "none" && new DOMMatrixReadOnly(style(el).transform).m41 !== 0) || slides(up(el))));
    const all = { left: -1e9, top: -1e9, right: 1e9, bottom: 1e9 };
    const pane = memo(el => { // the window through which the content of el shows; what a finger can scroll into it is not cut off
      if (!el || el === moving || el === document.documentElement || el === document.body) return all;
      const s = style(el);
      let around = up(el);
      if (s.position === "absolute") while (around && style(around).position === "static" && style(around).transform === "none") around = up(around);
      const outer = s.position === "fixed" ? all : pane(around);
      const [x, y] = [s.overflowX, s.overflowY].map(o => o !== "visible");
      if (!x && !y) return outer;
      const r = el.getBoundingClientRect(), scrolls = [s.overflowX, s.overflowY].map(o => /auto|scroll/.test(o));
      return {
        left: x ? Math.max(outer.left, r.left) : outer.left, right: x ? Math.min(outer.right, r.right) : outer.right,
        top: y ? Math.max(outer.top, r.top) : outer.top, bottom: y ? Math.min(outer.bottom, r.bottom) : outer.bottom,
        x: outer.x || (x && scrolls[0] && el.scrollWidth > el.clientWidth + 1), y: outer.y || (y && scrolls[1] && el.scrollHeight > el.clientHeight + 1),
      };
    });
    const add = (kind, el, detail, box = el.getBoundingClientRect(), where = area(el)) => {
      const family = `${kind} ${where} ${simple(up(el) || el)} ${simple(el)}`, fixed = !(moving && inside(moving, el) && !pinned(el));
      if (found.has(family)) found.get(family).count++; // elements that look alike have the same cause
      else found.set(family, { kind, detail, area: where, selector: selector(el), count: 1, fixed,
        x: box.left, y: box.top + (fixed ? 0 : start), w: box.right - box.left, h: box.bottom - box.top });
    };

    // Lines of text and controls: each is one box that must be readable or reachable somewhere on the way down.
    const boxes = [];
    const push = (el, text, read) => {
      boxes.push({ el, text, read, box: read(), moves: !!moving && inside(moving, el) && !pinned(el), seen: 0, free: 0, by: null });
    };
    const ink = memo(node => { // from where to where the letters of a line reach; the box of a line is higher, depending on the font
      const s = style(node.parentElement || node.getRootNode().host), text = short(node.data, 300);
      pen().font = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
      const m = pen().measureText(s.textTransform === "uppercase" ? text.toUpperCase() : text);
      return [m.fontBoundingBoxAscent - m.actualBoundingBoxAscent, m.fontBoundingBoxAscent + m.actualBoundingBoxDescent];
    });
    const letters = (node, r) => ({ left: r.left, right: r.right, width: r.width, top: Math.max(r.top, r.top + ink(node)[0]), bottom: Math.min(r.bottom, r.top + ink(node)[1]) });
    const controls = [], images = [];
    for (const node of nodes(document.body || document.documentElement)) {
      const el = node.nodeType === 3 ? node.parentElement || node.getRootNode().host : node;
      if (boxes.length > 3000 || !visible(el)) continue;
      if (node.nodeType === 3) {
        if (!node.data.trim() || el.closest("svg,select,option,textarea,script,style,noscript")) continue;
        range.selectNodeContents(node);
        [...range.getClientRects()].forEach((r, i) => {
          if (r.width > 1 && r.height > 1) push(el, true, () => (range.selectNodeContents(node), letters(node, range.getClientRects()[i] || r)));
        });
      } else {
        const [part, whole] = landmark(el);
        if (whole === el && el.offsetHeight && !areas.some(a => a.name === part)) {
          const r = el.getBoundingClientRect(), fixed = !(moving && inside(moving, el) && !pinned(el));
          areas.push({ name: part, fixed, x: r.left, y: r.top + (fixed ? 0 : start), w: r.width, h: r.height });
        }
        if (el.localName === "img") images.push(el);
        if (el.matches(CONTROLS) && el.getClientRects().length) {
          controls.push(el);
          push(el, false, () => el.getClientRects()[0] || el.getBoundingClientRect());
        }
      }
    }

    // Cut off, too small, hard to tap
    const told = { cut: new Set(), font: new Set() };
    const once = (kind, el) => !told[kind].has(el) && told[kind].add(el);
    for (const line of boxes) {
      const { el, box } = line, hole = pane(el);
      const w = Math.min(box.right, hole.right) - Math.max(box.left, hole.left), h = Math.min(box.bottom, hole.bottom) - Math.max(box.top, hole.top);
      line.cut = { left: Math.max(hole.left - box.left, 0), right: Math.max(box.right - hole.right, 0), top: Math.max(hole.top - box.top, 0), bottom: Math.max(box.bottom - hole.bottom, 0) };
      line.hidden = w < 2 || h < 2 || hole.right - hole.left < 3 || hole.bottom - hole.top < 3 || box.right < 1 || (box.left > W - 1 && !sideways);
      if (line.hidden || !line.text) continue;
      const lines = parseFloat(style(el).webkitLineClamp) > 0 || style(up(el) || el).textOverflow === "ellipsis" || style(el).textOverflow === "ellipsis";
      const important = el.closest("h1,h2,h3,button,label,nav,[role=button]"); // elsewhere, a shortened text is a decision
      const edge = sideways || slides(el) ? 0 : Math.max(Math.min(box.right, hole.right) - W, -Math.max(box.left, hole.left));
      const [x, y] = [slides(el) || hole.x ? 0 : box.right - box.left - w, hole.y ? 0 : box.bottom - box.top - h];
      if (lines ? x > 2 && important && once("cut", el) : (x > 2 || y > (box.bottom - box.top) * 0.15) && once("cut", el)) {
        add("cut", el, lines ? `«${short(el.innerText)}» ends in …, ${Math.round(x)} px are missing` :
          `«${short(el.innerText)}» is cut off, ${Math.round(Math.max(x, y))} px are missing ${x > y ? "at the side" : "in height"}`, box);
      } else if (edge > 2 && once("cut", el)) {
        add("cut", el, `«${short(el.innerText)}» runs ${Math.round(edge)} px off the screen, and the page does not scroll sideways`, box);
      }
      if (fits && parseFloat(style(el).fontSize) < 11 && !el.closest("sup,sub") && once("font", el)) {
        add("font", el, `${parseFloat(style(el).fontSize)} px: «${short(el.innerText)}»`, box);
      }
    }

    // What a finger can hit: the control, everything in it and its labels
    const reach = memo(el => {
      const parts = [el, ...[...el.querySelectorAll("*")].slice(0, 30), ...(el.labels || [])].filter(visible).flatMap(p => [...p.getClientRects()]);
      return { left: Math.min(...parts.map(p => p.left)), top: Math.min(...parts.map(p => p.top)), right: Math.max(...parts.map(p => p.right)), bottom: Math.max(...parts.map(p => p.bottom)) };
    });
    const middle = b => [(b.left + b.right) / 2, (b.top + b.bottom) / 2];
    const tiny = new Set();
    for (const el of fits ? controls : []) {
      const b = reach(el), [w, h] = [b.right - b.left, b.bottom - b.top], [x, y] = middle(b);
      if (Math.min(w, h) >= 24 || w < 2 || h < 2 || el.disabled || el.tabIndex < 0) continue;
      const block = up(el);
      if (style(el).display === "inline" && block && block.innerText?.length > (el.innerText?.length || 0) + 10) continue; // a link within a sentence
      const close = controls.some(other => {
        const o = reach(other), [ox, oy] = middle(o), small = Math.min(o.right - o.left, o.bottom - o.top) < 24;
        const dx = small ? ox - x : Math.max(o.left - x, 0, x - o.right), dy = small ? oy - y : Math.max(o.top - y, 0, y - o.bottom);
        return Math.hypot(dx, dy) < (small ? 24 : 12) && !inside(other, el) && !inside(el, other) && visible(other);
      });
      if (close || Math.max(w, h) < 24) tiny.add(el);
    }

    // Down the page once, in one go: nobody sees it, and the page only learns that it is where it was.
    const over = [], checked = new Set();
    const last = moving ? moving.scrollHeight - moving.clientHeight : 0;
    const paints = memo(el => rgba(style(el).backgroundColor)[3] > 0.5 || style(el).backgroundImage !== "none" || /^(img|video|canvas|iframe|svg)$/.test(el.localName));
    const related = (a, b) => inside(a, b) || inside(b, a) || [...(a.labels || [])].some(l => inside(l, b));
    const blocker = (line, x, y) => {
      if (style(line.el).pointerEvents === "none") return null; // such as a label that floats in its field: nobody can tell what lies above it
      for (const hit of line.el.getRootNode().elementsFromPoint(x, y)) {
        if (related(line.el, hit)) return null;
        if (line.text ? paints(hit) : !(line.el.href && line.el.href === hit.closest("a")?.href)) return hit;
      }
      return null;
    };
    let through = false;
    for (let i = 0, y = 0; i < 40 && !through; i++, y += H * 0.6) {
      through = y >= last;
      moving?.scrollTo({ top: Math.min(y, last), behavior: "instant" });
      const shift = (moving?.scrollTop ?? 0) - start;
      const here = [];
      for (const line of boxes) {
        if (line.hidden) continue;
        const r = line.moves ? line.box : line.read(), dy = line.moves ? shift : 0, { cut } = line;
        const b = { left: Math.max(r.left + cut.left, 0), right: Math.min(r.right - cut.right, W), top: r.top + cut.top - dy, bottom: r.bottom - cut.bottom - dy };
        const [x, m] = middle(b);
        line.now = b;
        if (m < 0 || m >= H || b.right - b.left < 1) continue;
        line.seen++;
        const spots = line.text && b.right - b.left > 60 ? [x, b.left + 10, b.right - 10] : [x]; // an icon at the edge of a field does no harm
        const by = spots.map(s => blocker(line, s, m)).find(Boolean);
        if (by) line.by ??= by;
        else line.free++;
        if (by) continue;
        here.push(line);
        if (line.text && !checked.has(line.el)) {
          checked.add(line.el);
          const ratio = contrast(line.el, x, m);
          if (ratio < 3 && !line.el.closest(":disabled,[aria-disabled=true]")) add("contrast", line.el, `«${short(line.el.innerText)}» has a contrast of ${ratio.toFixed(1)}`, line.box);
        }
        if (!line.text && tiny.has(line.el) && [[-11, 0], [11, 0], [0, -11], [0, 11]].every(([p, q]) => {
          const hit = line.el.getRootNode().elementsFromPoint(x + p, m + q)[0];
          return hit && (inside(line.el, hit) || [...(line.el.labels || [])].some(l => inside(l, hit)));
        })) tiny.delete(line.el); // larger than it looks, thanks to an invisible border
      }
      const texts = here.filter(l => l.text);
      texts.forEach((a, n) => {
        for (const b of texts.slice(n + 1)) {
          const high = Math.min(a.now.bottom, b.now.bottom) - Math.max(a.now.top, b.now.top), low = Math.min(a.now.bottom - a.now.top, b.now.bottom - b.now.top);
          const wide = Math.min(a.now.right, b.now.right) - Math.max(a.now.left, b.now.left);
          if (high < low * 0.25 || wide < 4 || a.moves !== b.moves || a.el === b.el || over.some(o => o.has(a.el) && o.has(b.el))) continue;
          if (inside(a.el, b.el) || inside(b.el, a.el) || a.el.innerText === b.el.innerText || a.el.closest("sup,sub") || b.el.closest("sup,sub")) continue;
          over.push(new Set([a.el, b.el]));
          const [upper, lower] = a.el.compareDocumentPosition(b.el) & 4 ? [b, a] : [a, b];
          add("covered", upper.el, `«${short(upper.el.innerText)}» lies on top of «${short(lower.el.innerText)}» (${selector(lower.el)})`, upper.box);
        }
      });
    }
    moving?.scrollTo({ top: start, behavior: "instant" });

    const passed = boxes.filter(line => !line.hidden && (through || line.now.bottom < H * 0.4)), hiders = new Map(); // on a page without end, the rest might still have come out
    for (const line of passed) if (line.seen && !line.free) hiders.set(line.by, [...(hiders.get(line.by) || []), line]);
    for (const [el, lines] of hiders) {
      const victims = new Set(lines.map(l => l.el)), { el: first, box } = lines.find(l => !l.text) || lines[0], where = area(area(el) === "content" ? first : el);
      const more = victims.size > 1 ? `${victims.size} elements, the first is ` : "";
      const text = name(first) || short(first.innerText);
      add("covered", el, `hides ${more}${text && `«${text}» `}(${selector(first)}) wherever the page is scrolled to`, box, where);
    }
    for (const line of passed) { // 100vh is the height without the bars of Safari
      if (!line.seen && !line.text && line.moves === !!moving && line.now.top > H - 20 && line.now.bottom <= screen.height + 1 && !pinned(line.el)) {
        add("below", line.el, `${called(line.el)}lies ${Math.round(line.now.bottom - H)} px below the edge of the screen, and nothing scrolls there`, line.box);
      }
    }
    for (const el of tiny) {
      const b = reach(el);
      add("target", el, `${called(el)}is ${Math.round(b.right - b.left)} × ${Math.round(b.bottom - b.top)} px`, b);
    }

    function contrast(el, x, y) { // 1 to 21; 21 also if a picture lies behind the text and nobody can tell
      const s = style(el), layers = [];
      if (s.textShadow !== "none") return 21;
      let solid = false;
      for (const at of el.getRootNode().elementsFromPoint(x, y)) {
        if (layers.length === 0 && !related(el, at)) continue;
        const pseudo = ["::before", "::after"].some(p => {
          const q = getComputedStyle(at, p);
          return q.content !== "none" && q.position === "absolute" && (q.backgroundImage !== "none" || rgba(q.backgroundColor)[3] > 0);
        });
        if (pseudo || style(at).backgroundImage !== "none" || (at !== el && /^(img|video|canvas|iframe|svg)$/.test(at.localName))) return 21;
        layers.push(rgba(style(at).backgroundColor));
        if ((solid = layers.at(-1)[3] > 0.98)) break;
      }
      const dark = style(document.documentElement).colorScheme.includes("dark") && (setup.scheme || (matchMedia("(prefers-color-scheme: dark)").matches && "dark")) === "dark";
      const below = layers.reduceRight((under, over) => mix(over, under), solid ? [0, 0, 0, 1] : dark ? [30, 30, 30, 1] : [255, 255, 255, 1]);
      const color = [...rgba(s.webkitTextFillColor || s.color)];
      for (let at = el; at; at = up(at)) color[3] *= +style(at).opacity;
      const [a, b] = [light(below), light(mix(color, below))];
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    }

    // The page as a whole
    const page = document.documentElement, screenful = { left: 0, top: 0, right: W, bottom: H };
    if (!fits) add("viewport", page, `Safari lays the page out ${W} px wide and shrinks it to the ${glass} px of the screen`, screenful, "content");
    if (!boxes.length && !document.querySelector("img,svg,canvas,video,iframe")) add("blank", page, "no text, no picture, no button", screenful, "content");
    if (sideways) {
      const out = memo(el => {
        const r = el.getBoundingClientRect();
        return visible(el) && r.width > 0 && Math.min(r.right, pane(up(el)).right) > W + 1 && style(el).position !== "fixed";
      });
      const wide = [...document.querySelectorAll("body *")].filter(el => out(el) && !(up(el) !== document.body && up(el) !== document.documentElement && out(up(el))));
      const texts = boxes.filter(l => l.text && !l.hidden && l.box.right > W + 1 && !out(l.el) && pane(l.el).right > W + 1).map(l => l.el);
      for (const el of [...new Set([...wide, ...texts])].slice(0, 5)) {
        const right = Math.max(el.getBoundingClientRect().right, ...boxes.filter(l => l.el === el).map(l => l.box.right));
        add("wide", el, `reaches ${Math.round(right - W)} px beyond the right edge, the screen is ${W} px wide`);
      }
      if (!wide.length && !texts.length) add("wide", document.body, `the page is ${ground().scrollWidth} px wide, the screen ${W} px`);
    }
    for (const img of images) {
      const s = style(img), source = img.currentSrc || img.src;
      if (img.complete && !img.naturalWidth && source) add("image", img, `${source.startsWith("data:") ? "a data: address" : source} did not load`);
      const [w, h] = [img.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight), img.clientHeight - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom)];
      const bent = (w / h) / (img.naturalWidth / img.naturalHeight);
      if (w > 20 && h > 20 && s.objectFit === "fill" && !/svg/i.test(source) && (bent > 1.1 || bent < 0.9)) {
        add("bent", img, `shown as ${Math.round(w)} × ${Math.round(h)} px, but the picture is ${img.naturalWidth} × ${img.naturalHeight}`);
      }
    }
    for (const el of controls) {
      const size = Math.round(parseFloat(style(el).fontSize) * 10) / 10;
      if (fits && kind(el) === "field" && !/^(range|color|file)$/.test(el.type) && size < 16 && !/user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*1(\.0*)?\s*(,|$)/.test(document.querySelector("meta[name=viewport i]")?.content)) {
        add("zoom", el, `${called(el)}has text of ${size} px`);
      }
      const hash = el.getAttribute("href") || "";
      if (/^#[^/!]/.test(hash) && hash !== "#top" && !el.matches("[onclick],[role=button],[data-toggle],[data-bs-toggle]")) {
        const target = decoded(hash.slice(1));
        if (!document.getElementById(target) && !document.getElementsByName(target).length) add("link", el, `${called(el)}leads to ${hash}, which does not exist`);
      }
    }

    const open = new Set(boxes.filter(line => !line.hidden).map(line => line.el));
    for (const line of [...hiders.values()].flat()) if (!line.text) open.delete(line.el); // the report already says that nobody can touch it
    const shown = el => open.has(el) || (!visible(el) && [...(el.labels || [])].some(l => visible(l) && l.getClientRects().length)); // own drawings of a checkbox
    const colors = [...document.querySelectorAll("body, body *")].slice(0, 400).filter(visible).map(el => style(el).color + style(el).backgroundColor);
    return {
      ...view(), found: [...found.values()], areas, problems, colors: [...new Set([style(document.documentElement).backgroundColor, ...colors])].join(" "),
      links: links(shown), forms: forms(shown), ...menu(shown), part: boxes.length > 3000 || !through,
    };
  }

  // ---- What the test can try out

  const RISKY = /log.?(out|off)|sign.?(out|off)|abmelden|ausloggen|delete|remove|lösch|entfernen|unsubscribe|abbestellen|déconn|supprimer|esci|elimina|cerrar.ses|eliminar/i;
  const BURGER = /menu|menü|nav|burger|toggle|☰/i;

  function links(shown) {
    const found = new Map();
    for (const el of document.querySelectorAll("a[href]:not([aria-haspopup], [aria-expanded])")) { // those open a submenu
      if (!el.host) continue; // mailto: and the like, and links in an SVG
      const address = new URL(el.href), route = /^#[/!]/.test(address.hash) ? address.hash : ""; // some apps keep their pages behind the #
      const here = address.pathname + address.search === location.pathname + location.search && (!route || route === location.hash);
      if (address.origin !== location.origin || here || el.target === "_blank" || el.hasAttribute("download") || RISKY.test(el.innerText + address.href)) continue;
      if (!found.has(address.href) || (!shown(found.get(address.href)) && shown(el))) found.set(address.href, el);
    }
    const [first, rest] = [true, false].map(wanted => [...found.values()].filter(el => (area(el) === "navigation") === wanted));
    return [...first, ...rest].slice(0, 30).map(el => ({ selector: selector(el), text: name(el), area: area(el), shown: shown(el) }));
  }
  function menu(shown) { // how much of the navigation can be seen, and the button that opens the rest on a small screen
    const all = [...document.querySelectorAll("a[href]")].filter(el => area(el) === "navigation"), nav = all.filter(shown).length;
    if (nav < all.length) for (const el of document.querySelectorAll("button,summary,[role=button],[aria-expanded],label[for]")) {
      const words = [el.getAttribute("aria-label"), el.getAttribute("aria-controls"), el.id, el.getAttribute("class"), short(el.innerText)].join(" ");
      if ((shown(el) || el.localName === "label") && el.getAttribute("aria-expanded") !== "true" && BURGER.test(words) && el.getBoundingClientRect().top < 200) {
        return { nav, menu: selector(el) };
      }
    }
    return { nav, menu: "" };
  }
  function forms(shown) {
    const groups = new Map();
    for (const el of document.querySelectorAll("input,textarea,select")) {
      if (!shown(el) || el.disabled || el.readOnly || /^(hidden|submit|button|reset|image)$/.test(el.type)) continue;
      const fields = groups.get(el.form) || groups.set(el.form, []).get(el.form);
      fields.push({ selector: selector(el), text: name(el), type: el.type, most: el.maxLength > 0 ? el.maxLength : 0 });
    }
    return [...groups].map(([form, fields]) => ({ selector: form ? selector(form) : "", fields: fields.slice(0, 12) }));
  }

  // ---- What the PC can ask for

  let landing = null, watch = new AbortController(); // the touch the PC has announced, and what waits for it
  const GESTURE = ["pointerdown", "pointermove", "pointerup", "pointercancel", "touchstart", "touchmove", "touchend", "touchcancel",
    "mousedown", "mousemove", "mouseup", "mouseover", "mouseenter", "click", "contextmenu"];
  function arm(target) { // the next touch may only reach the target; anywhere else, or without a target, the page must not notice it
    watch.abort();
    const mine = watch = new AbortController();
    let land, hit = null;
    const guard = event => {
      if (hit === null) {
        const at = event.touches?.[0] || event, on = event.composedPath()[0];
        const el = on instanceof Element ? on : document.documentElement;
        hit = !!target && (inside(target, el) || [...(target.labels || [])].some(l => inside(l, el)));
        land({ ...view(), x: at.clientX, y: at.clientY, hit, on: selector(el) });
        setTimeout(() => mine.abort(), 700);
      }
      if (hit) return;
      event.stopImmediatePropagation();
      if (event.cancelable) event.preventDefault();
    };
    landing = new Promise(done => (land = done));
    GESTURE.forEach(type => addEventListener(type, guard, { capture: true, passive: false, signal: mine.signal }));
    if (!target) { // a frame in the page would keep the touch to itself, and over «Buy» a person would be asked: so a blank sheet lies over everything
      const pane = document.createElement("div");
      pane.style.cssText = "all: initial; position: fixed; inset: 0; z-index: 2147483647; background: Canvas";
      document.documentElement.append(pane);
      mine.signal.addEventListener("abort", () => pane.remove());
    }
  }

  const commands = {
    async survey() {
      await settle();
      const m = mover(), start = m?.scrollTop;
      for (let i = 0, y = 0; m && i < 30 && y < m.scrollHeight - m.clientHeight; i++) { // some things only load or appear once they are in view
        y = Math.min((i + 1) * innerHeight * 0.8, m.scrollHeight - m.clientHeight);
        m.scrollTo({ top: y, behavior: "instant" });
        await pause(60);
      }
      m?.scrollTo({ top: start, behavior: "instant" });
      await settle();
      return survey();
    },
    async view({ quiet }) {
      if (quiet) await settle();
      return view();
    },
    async scroll({ to }) {
      mover()?.scrollTo({ top: to, behavior: "instant" });
      await settle(1500);
      return view();
    },
    // Bring an element to the middle of the screen, say where to touch it, and watch over the touch.
    async aim({ at }) {
      let spot = { x: null, y: null };
      if (!at) return arm(null), { ...view(), ...spot };
      const el = find(at), labels = [...(el?.labels || [])], parts = [el, ...(el?.children || []), ...labels];
      (el?.getClientRects().length ? el : labels[0])?.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
      await settle(1500);
      const boxes = parts.flatMap(part => [...(part?.getClientRects() || [])]);
      for (const r of boxes) {
        for (const [fx, fy] of [[0.5, 0.5], [0.25, 0.5], [0.75, 0.5]]) {
          const x = r.left + r.width * fx, y = r.top + r.height * fy, hit = el.getRootNode().elementsFromPoint(x, y)[0];
          if (hit && (inside(el, hit) || labels.some(l => inside(l, hit)))) return arm(el), { ...view(), x, y };
          if (!hit) spot = { x, y }; // beside the page
        }
      }
      return boxes.length ? { ...view(), ...spot } : null;
    },
    async landed() {
      return landing;
    },
    async field({ at }) {
      const el = find(at);
      return { ...view(), ready: !!el && el.getRootNode().activeElement === el, holds: el ? String(el.value).length : 0, on: !!el?.checked };
    },
    async places() {
      await settle(1500);
      const now = view(), spots = [];
      for (const el of nodes(document.body)) {
        const r = el.nodeType === 1 && el.matches(CONTROLS) && el.getClientRects()[0], x = r && r.left + r.width / 2 - now.left, y = r && r.top + r.height / 2 - now.top;
        if (!r || x < 0 || y < 0 || x > now.width || y > now.height) continue;
        const hit = el.getRootNode().elementsFromPoint(x + now.left, y + now.top)[0];
        if (hit && (inside(el, hit) || [...(el.labels || [])].some(l => inside(l, hit)))) {
          spots.push({ kind: kind(el), text: name(el), state: state(el), x: x + now.left, y: y + now.top, w: r.width, h: r.height });
        }
      }
      return { ...now, spots };
    },
    async go({ to }) {
      setTimeout(() => location.assign(to), 20); // after the answer
    },
  };

  // An open connection outlives a Content-Security-Policy that stands in a <meta> tag further down; new requests would not.
  let tries = 0;
  function connect() {
    if (++tries > 6) return; // the test is over
    const socket = new WebSocket(`ws://${location.host}${setup.room}/socket`);
    socket.onopen = () => {
      tries = 0;
      socket.send(JSON.stringify({ hello: location.href }));
    };
    socket.onmessage = async event => {
      const { id, ask, ...rest } = JSON.parse(event.data);
      if (ask !== "landed") watch.abort(); // whatever comes next, the last touch is over
      let answer;
      try {
        answer = { id, ok: (await commands[ask](rest)) ?? null };
      } catch (error) {
        answer = { id, error: `${error} ${error.stack}` };
      }
      socket.send(JSON.stringify(answer));
    };
    socket.onclose = () => { // also when Safari brings the previous page back as it was, without its connections
      watch.abort();
      setTimeout(connect, 300);
    };
  }
  if (!framed) connect();
})
