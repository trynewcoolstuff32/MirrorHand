// SPDX-License-Identifier: FSL-1.1-MIT
/** Everything around the pages: sidebar, search, the bar with back and forward, what an AI is doing, and the state of the connection. */

import { button, complain, empty, spinner, tile } from "./controls.js";
import { el, fresh } from "./dom.js";
import { GROUPS, PAGES } from "./pages.js";
import { call, missing, watch } from "./server.js";
import { symbol } from "./symbols.js";
import { actor, doing, findable, say } from "./words.js";

const main = el("main", { id: "main", tabindex: -1 });
const heading = el("span.heading", { "aria-hidden": "true" }); // the title again, once the large one has scrolled away
const news = el("span.hidden", { role: "status" }); // for screen readers: what changes without a press
const list = el("div.pages");
const back = arrow("back", () => history.back());
const forward = arrow("forward", () => history.forward());
const side = el("nav.side", { id: "side", "aria-label": say("pages") });
const narrow = matchMedia("(width < 700px)");
let shown = new AbortController(); // ends with the page that is shown
let version = null;

function arrow(name, onclick) {
  return el("button", { type: "button", "aria-label": say(name), onclick }, symbol(name));
}

export function build() {
  const mark = el("img", { src: "icon.svg", alt: "", width: 30, height: 30 });
  const open = el("button.open", { type: "button", "aria-label": say("sidebar"), "aria-controls": "side", onclick: () => slide(true) }, symbol("sidebar"));
  const hide = el("button.hide", { type: "button", "aria-label": say("sidebar.hide"), onclick: () => slide(false) }, symbol("sidebar"));
  side.append(el("header", null, mark, el("strong", null, "MirrorHand"), hide), search(), phone(), list);
  document.body.append(side, el("div.veil", { onclick: () => slide(false) }), el("div.bar", null, el("div.glass", null, open, back, forward), heading, activity(), news), main);
  every();
  addEventListener("hashchange", go);
  addEventListener("keydown", keys);
  addEventListener("contextmenu", (e) => e.target.closest("input, .selectable") || e.preventDefault()); // a program, not a web page
  watch(connection);
}

// ---------- Pages ----------

const decoded = (text) => {
  try {
    return decodeURIComponent(text);
  } catch {
    return text; // somebody wrote a bare «%»
  }
};

const place = () => {
  const [path, query] = location.hash.replace(/^#\//, "").split("?");
  const [id, ...rest] = path.split("/").map(decoded);
  return { page: PAGES.find((p) => p.id === id) ?? PAGES[0], rest: rest.join("/"), query: new URLSearchParams(query) };
};

/** Shows the page of the address. The old one stays until the new one has its data, so nothing flickers. */
async function go() {
  shown.abort();
  shown = new AbortController();
  const { signal } = shown, { page, rest, query } = place();
  const title = el("h1", { tabindex: -1 }, say(page.id)), body = el(`div.page${rest ? ".deeper" : ""}`, { "data-page": page.id }, title);
  const name = (words) => {
    title.textContent = heading.textContent = words;
    document.title = `${words} · MirrorHand`;
  };
  name(say(page.id));
  for (const a of list.querySelectorAll("a")) a.toggleAttribute("aria-current", a.dataset.page === page.id && !query.has("row"));
  list.querySelectorAll("a[aria-current]").forEach((a) => a.setAttribute("aria-current", "page"));
  back.disabled = !(window.navigation?.canGoBack ?? true);
  forward.disabled = !(window.navigation?.canGoForward ?? true);
  slide(false);
  const waiting = el("div.waiting", null, spinner());
  const late = setTimeout(() => (body.append(waiting), main.replaceChildren(body)), 200);
  signal.addEventListener("abort", () => clearTimeout(late));
  try {
    await page.show({ body, rest, query, signal, name, watch: (listener) => watch(listener, signal) });
  } catch (error) {
    if (signal.aborted) return;
    if (!error.code) console.error(error); // a mistake in the page itself
    body.append(error.code === "NOT_AVAILABLE" ? empty({ icon: page.icon, colour: page.colour, title: say("missing"), note: say("missing.note") })
      : empty({ icon: "alert", colour: "orange", title: say("failed"), note: error.message, action: button(say("again"), go) }));
  }
  if (signal.aborted) return;
  clearTimeout(late);
  waiting.remove();
  if (!body.isConnected) main.replaceChildren(body);
  const row = query.get("row") && body.querySelector(`[data-row~="${CSS.escape(query.get("row"))}"]`); // one place may answer to several ids
  if (row) {
    row.scrollIntoView({ block: "center" });
    row.classList.add("found");
    (row.querySelector("input, select, button, [tabindex]") ?? title).focus({ preventScroll: true });
  } else {
    scrollTo(0, 0);
    if (!side.contains(document.activeElement)) title.focus({ preventScroll: true }); // a screen reader says where we are
  }
}

function link(page, row) {
  const to = `#/${page.id}${row ? `?row=${row}` : ""}`;
  return el("a", { href: to, "data-page": page.id, onclick: () => to === location.hash && go() }, tile(page.icon, page.colour), el("span", null, say(row ?? page.id), row && el("small", null, say(page.id))));
}

const shows = (page) => !missing.has(page.id);
const every = () => fill(GROUPS.map((pages) => pages.filter(shows).map((page) => link(page))));

/** No way leads to a page whose service this MirrorHand does not have, or to a setting that would do nothing. */
async function look() {
  const before = missing.size, mark = (id, there) => missing[there ? "delete" : "add"](id);
  const [now] = await Promise.all([call("GET /v1/settings").catch(() => ({})), ...PAGES.filter((page) => page.needs).map(async ({ id, needs }) =>
    mark(id, await call(needs).then(() => true, (error) => error.code !== "NOT_AVAILABLE")))]);
  mark("brightness", "brightness" in now);
  mark("notify.phone", "phone" in (now.notify ?? {}));
  if (missing.size !== before) every();
}

const fill = (groups) => list.replaceChildren(...groups.map((links) => el("ul", { role: "list" }, links.map((a) => el("li", null, a)))));

// ---------- Search ----------

const fold = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").replaceAll("ß", "ss").toLowerCase();

/** Rows of all pages whose words, remark or synonyms contain everything that was typed. Those with more of it in their title come first. */
function find(typed) {
  const parts = fold(typed).split(/\s+/).filter(Boolean), found = [];
  for (const page of PAGES.filter(shows)) {
    for (const row of [null, ...(page.find ?? []).filter((id) => !missing.has(id))]) {
      const [title, ...more] = findable(row ?? page.id).map(fold), all = [title, ...more, row ? fold(say(page.id)) : ""].join(" ");
      if (!parts.every((p) => all.includes(p))) continue;
      const far = (p) => (title.startsWith(p) ? 0 : ` ${title}`.includes(` ${p}`) ? 1 : title.includes(p) ? 2 : 3);
      found.push([parts.reduce((sum, p) => sum + far(p), 0), link(page, row)]);
    }
  }
  return found.sort((a, b) => a[0] - b[0]).map(([, a]) => a);
}

function search() {
  const said = el("span.hidden", { role: "status" });
  const field = el("input", { type: "search", placeholder: say("search"), "aria-label": say("search"), "aria-controls": (list.id = fresh("pages")), spellcheck: "false" });
  const clear = el("button", { type: "button", "aria-label": say("search.clear"), hidden: true, onclick: () => (reset(), field.focus()) }, symbol("cross"));
  const reset = () => {
    field.value = "";
    show();
  };
  const show = () => {
    const typed = field.value.trim();
    clear.hidden = !typed;
    if (!typed) every();
    const found = typed ? find(typed) : [];
    if (found.length) fill([found]);
    if (typed && !found.length) list.replaceChildren(el("p.nothing", null, el("strong", null, say("search.none")), say("search.none.note")));
    said.textContent = typed ? say("search.found", found.length) : "";
  };
  field.addEventListener("input", show);
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && field.value.trim()) list.querySelector("a")?.click();
    else if (e.key === "Escape" && field.value) reset();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  return el("div.search", { role: "search" }, symbol("search"), field, clear, said);
}

function keys(e) {
  if (document.querySelector("dialog[open]")) return;
  const links = [...side.querySelectorAll("input[type=search], .pages a")], at = links.indexOf(document.activeElement);
  if (e.ctrlKey && e.key.toLowerCase() === "f") {
    slide(true);
    links[0].focus();
    links[0].select();
  } else if (at >= 0 && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    links[at + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
  } else if (e.key === "Escape" && side.classList.contains("out")) {
    slide(false);
  } else return;
  e.preventDefault();
}

/** On a narrow window the sidebar lies over the page. */
function slide(out) {
  const was = side.classList.contains("out");
  side.classList.toggle("out", out);
  main.inert = out && narrow.matches;
  if (out && !was && narrow.matches) side.querySelector("[aria-current], input").focus();
  if (!out && was) main.focus({ preventScroll: true });
}

narrow.addEventListener("change", () => slide(false));

// ---------- The iPhone and the AI ----------

function phone() {
  const name = el("strong"), state = el("small"), box = el("a.phone-chip", { href: "#/devices" }, tile("phone", "dark"), el("span", null, name, state));
  watch(({ status }) => {
    if (!status) return;
    const ready = status.state !== "offline" && !status.bluetooth ? "no.control" : `state.${status.state}`;
    name.textContent = status.phone?.name || say("phone");
    state.textContent = say(ready);
    box.dataset.state = ready === "no.control" ? "approval" : status.state;
  });
  return box;
}

/**
 * What an AI is doing, on every page but the overview, which shows it large. Only the words change from step to step: an AI makes
 * several per second, and a button that is built anew is gone between press and release.
 */
function activity() {
  const signs = { ai: el("span.wave", null, el("i"), el("i"), el("i"), el("i")), approval: symbol("alert"), human: symbol("person") };
  const words = el("a", { href: "#/overview" }), box = el("div.capsule", { hidden: true }, words);
  const control = (action) => el("button", { type: "button", "aria-label": say(action), onclick: () => call(`POST /v1/${action}`, {}).catch(complain) }, symbol(action === "pause" ? "pause" : "play"));
  const pause = control("pause"), resume = control("resume");
  box.prepend(...Object.values(signs));
  box.append(pause, resume);
  watch(({ status }, before) => {
    if (!status) return;
    const { state, who, ask, paused } = status, name = actor(who);
    const said = { ai: `${name} ${doing(status)}`, approval: say("asks", name), human: paused && say("in.control") }[state];
    box.hidden = !said;
    if (before.status?.state !== state) news.textContent = state === "approval" ? `${said}: ${ask?.text}` : said || "";
    if (!said) return;
    words.textContent = said;
    for (const [s, sign] of Object.entries(signs)) sign.toggleAttribute("hidden", s !== state);
    pause.hidden = state === "human";
    resume.hidden = !pause.hidden;
  });
  return box;
}

// ---------- The connection ----------

function connection({ link, status }, before) {
  document.body.dataset.link = link;
  const gone = link === "lost" || link === "out";
  main.inert = gone;
  document.querySelector(".away")?.remove();
  if (gone) {
    const words = el("div", null, el("strong", null, say(link)), el("p", null, say(`${link}.note`)));
    document.body.append(el(`div.away.${link}`, { role: "alert" }, link === "lost" ? spinner(say("loading")) : tile("door", "blue"), words));
  }
  if (link !== "open" || before.link === "open" || before.link === "hidden") return;
  if (version && version !== status.version) return location.reload(); // MirrorHand was updated, and this page belongs to the old one
  version = status.version;
  look().then(go);
}
