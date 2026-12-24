// SPDX-License-Identifier: FSL-1.1-MIT
/**
 * The controls of the studio. docs/STUDIO.md shows each of them. All return an element.
 *
 * An «onchange» may return a promise. If it fails, the control goes back to its old value and a toast says why, so a page never
 * shows a setting that MirrorHand has not taken.
 */

import { el, fresh } from "./dom.js";
import { symbol } from "./symbols.js";
import { known, say } from "./words.js";

// ---------- Lists ----------

/** A card with rows. title and note stand above and below it. Without rows there is no card either: null. */
export function group({ title, note, id }, ...rows) {
  const name = title && fresh("group"), card = el("div.card", null, ...rows);
  if (!card.hasChildNodes()) return null;
  return el("section.group", { "aria-labelledby": name, "data-row": id }, title && el("h2", { id: name }, title), card, note && el("p.remark", null, note));
}

/**
 * One line of a card. id is a key of words.js: it gives the title, the remark («id.note») and the place that the search leads to.
 * With href or onclick the whole row can be pressed.
 */
export function row({ id, title = say(id), note = known(`${id}.note`) && say(`${id}.note`), icon, colour, value, href, onclick, wide }, ...controls) {
  const name = fresh("row"), remark = note && fresh("note");
  const text = el("span.words", null, el("span.title", { id: name }, title), note && el("span.note", { id: remark }, note));
  for (const control of controls.flat()) {
    if (!control?.matches?.("[role], select, input, .keys") || control.hasAttribute("aria-label")) continue;
    control.setAttribute("aria-labelledby", `${name} ${control.id}`.trim()); // a button with an id says what it holds as well
    if (remark) control.setAttribute("aria-describedby", remark);
  }
  const tag = href ? "a" : onclick ? "button" : "div";
  return el(`${tag}.row${wide ? ".wide" : ""}`, { href, onclick, type: onclick && "button", "data-row": id },
    icon && tile(icon, colour), text,
    value != null && el("span.value", null, value),
    controls.length > 0 && el("span.controls", null, ...controls),
    href && el("span.more", null, symbol("forward")));
}

/** A card that shows its rows only when somebody opens it. */
export function fold({ title, value, id, open }, ...rows) {
  return el("details.card.fold", { open, "data-row": id },
    el("summary.row", null, el("span.words", null, el("span.title", null, title)), el("span.value", null, value), el("span.more", null, symbol("forward"))), ...rows);
}

/** A symbol in white on a coloured, rounded square. */
export const tile = (name, colour = "grey") => el(`span.tile.${colour}`, null, symbol(name));

// ---------- Values ----------

/** Sends a new value, and takes it back if MirrorHand refuses it. */
async function commit(onchange, value, undo) {
  try {
    await onchange(value);
  } catch (error) {
    undo();
    complain(error);
  }
}

export function toggle({ label, value, onchange }) {
  const box = el("input.switch", { type: "checkbox", role: "switch", checked: value, "aria-label": label });
  box.addEventListener("change", () => commit(onchange, box.checked, () => (box.checked = !box.checked)));
  return box;
}

/** One of 2 to 4 short choices. options: [[value, words], …] */
export function segmented({ label, value, options, onchange }) {
  const name = fresh("choice");
  const box = el("span.segmented", { role: "radiogroup", "aria-label": label, style: { "--n": options.length } },
    options.map(([v, words]) => el("label", null, el("input", { type: "radio", name, value: v, checked: v === value }), el("span", null, words))));
  return choice(box, value, options, onchange);
}

/** The same with a picture and a remark for each choice. options: [[value, words, remark, picture], …] */
export function tiles({ label, value, options, onchange }) {
  const name = fresh("choice");
  const box = el("span.tiles", { role: "radiogroup", "aria-label": label },
    options.map(([v, words, note, picture]) => el("label", null,
      el("input", { type: "radio", name, value: v, checked: v === value }), picture, el("strong", null, words), el("small", null, note))));
  return choice(box, value, options, onchange);
}

function choice(box, value, options, onchange) {
  let now = value;
  const show = (v) => {
    now = v;
    const at = options.findIndex(([o]) => o === v);
    box.style.setProperty("--at", at);
    box.querySelectorAll("input").forEach((input, i) => (input.checked = i === at));
  };
  box.addEventListener("change", ({ target }) => {
    const before = now;
    show(options.find(([o]) => String(o) === target.value)[0]);
    commit(onchange, now, () => show(before));
  });
  show(value);
  return box;
}

/** Several of a few. options: [[value, words, name for a screen reader], …]. onchange gets all values that are chosen. */
export function chips({ label, value, options, onchange = () => {} }) {
  const box = el("span.chips", { role: "group", "aria-label": label }, options.map(([v, words, name]) => el("label", null,
    el("input", { type: "checkbox", value: v, checked: value.includes(v), "aria-label": name }), el("span", { "aria-hidden": "true" }, words))));
  box.addEventListener("change", ({ target }) => commit(onchange, options.map(([v]) => v).filter((_, i) => box.querySelectorAll("input")[i].checked), () => (target.checked = !target.checked)));
  return box;
}

/** A line of text, or with type «password» or «time» one of those. Its value counts when the person leaves it or presses a button. */
export function field({ label, value = "", hint, type = "text" }) {
  // A code for once is nothing that the browser would offer to keep
  return el("input.field", { type, value, placeholder: hint, "aria-label": label, autocomplete: type === "password" ? "one-time-code" : "off", spellcheck: "false" });
}

/** One of many. options: [[value, words], …] */
export function select({ label, value, options, onchange }) {
  const box = el("select", { "aria-label": label },
    el("button", { type: "button" }, el("selectedcontent"), symbol("updown")), // only browsers with own menus show it
    options.map(([v, words]) => el("option", { value: v, selected: v === value }, words)));
  let now = value;
  box.addEventListener("change", () => {
    const before = now;
    now = options[box.selectedIndex][0];
    commit(onchange, now, () => {
      now = before;
      box.selectedIndex = options.findIndex(([v]) => v === before);
    });
  });
  return box;
}

/** A number that changes in steps. words(value) says it with its unit. */
export function stepper({ label, value, min, max, step = 1, words = String, onchange }) {
  let now = value, sent = value, timer = 0;
  const text = el("span.number");
  const less = el("button", { type: "button", tabindex: -1, "aria-hidden": "true", onclick: () => move(-step) }, symbol("minus"));
  const more = el("button", { type: "button", tabindex: -1, "aria-hidden": "true", onclick: () => move(step) }, symbol("plus"));
  const box = el("span.stepper", { role: "spinbutton", tabindex: 0, "aria-valuemin": min, "aria-valuemax": max, "aria-label": label }, text, less, more);
  const show = (v) => {
    now = v;
    text.textContent = words(v);
    box.setAttribute("aria-valuenow", v);
    box.setAttribute("aria-valuetext", words(v));
    less.disabled = v <= min;
    more.disabled = v >= max;
  };
  const move = (by, to = now + by) => {
    const next = Math.min(max, Math.max(min, to));
    if (next === now) return;
    show(next);
    clearTimeout(timer); // while somebody counts up, one request at the end is enough
    timer = setTimeout(() => {
      const before = sent;
      sent = now;
      commit(onchange, now, () => show((sent = before)));
    }, 400);
  };
  const keys = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step, PageUp: 5 * step, PageDown: -5 * step };
  box.addEventListener("keydown", (e) => {
    if (e.key in keys) move(keys[e.key]);
    else if (e.key === "Home") move(0, min);
    else if (e.key === "End") move(0, max);
    else return;
    e.preventDefault();
  });
  show(value);
  return box;
}

/** A value by feeling. words(value) says it, for example with «%». */
export function slider({ label, value, min, max, step = 1, words = String, onchange }) {
  const box = el("input.slider", { type: "range", min, max, step, value, "aria-label": label });
  let sent = value;
  const show = () => {
    box.style.setProperty("--at", (box.value - min) / (max - min));
    box.setAttribute("aria-valuetext", words(Number(box.value)));
  };
  box.addEventListener("input", show);
  box.addEventListener("change", () => {
    const before = sent;
    sent = Number(box.value);
    commit(onchange, sent, () => {
      box.value = sent = before;
      show();
    });
  });
  show();
  return box;
}

/** What Windows calls a key, whatever it prints together with Shift or AltGr. Only the old keyCode says that. */
const keyName = ({ keyCode: code }) => (code >= 112 && code <= 135 ? `F${code - 111}` : code === 32 ? "Space" : /^[0-9A-Z]$/.exec(String.fromCharCode(code))?.[0]);

/**
 * A combination of keys such as «Ctrl+Shift+H», or "" for none. A press starts the recording, Escape ends it, Backspace removes the
 * combination. A letter alone does not count, because nobody could type it any more.
 */
export function shortcut({ label, value, onchange }) {
  let now = value;
  const box = el("button.keys", { type: "button", id: fresh("keys"), "aria-label": label });
  const caps = (names) => names.map((k) => el("kbd", null, known(`key.${k}`) ? say(`key.${k}`) : k));
  const show = (combination) => {
    now = combination;
    box.classList.remove("listens");
    box.replaceChildren(...(now ? caps(now.split("+")) : [say("keys.none")]));
  };
  const take = (combination) => {
    const before = now;
    show(combination);
    if (now !== before) commit(onchange, now, () => show(before));
  };
  const listen = (held = []) => {
    box.classList.add("listens");
    box.replaceChildren(...(held.length ? caps(held) : []), say(held.length ? "keys.more" : "keys.press"));
  };
  const held = (e) => ["Ctrl", "Alt", "Shift", "Win"].filter((_, i) => [e.ctrlKey, e.altKey, e.shiftKey, e.metaKey][i]);
  box.addEventListener("click", () => listen());
  box.addEventListener("blur", () => show(now));
  box.addEventListener("keyup", (e) => box.classList.contains("listens") && listen(held(e)));
  box.addEventListener("keydown", (e) => {
    if (!box.classList.contains("listens")) return;
    const key = keyName(e), with_ = held(e);
    if (e.key === "Tab" && !with_.length) return; // goes on to the next control, as everywhere
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") show(now);
    else if (e.key === "Backspace" || e.key === "Delete") take("");
    else if (key && (key.length > 1 && key !== "Space" || with_.some((k) => k !== "Shift"))) take([...with_, key].join("+"));
    else listen(with_);
  });
  show(value);
  return box;
}

/**
 * A grip that moves its row in a list, by finger, mouse or arrow keys. onmove(from, to) puts the row there for good.
 * The rows are the children of the list; while one is moved, the others make room.
 */
export function grip({ label, onmove }) {
  const box = el("button.grip", { type: "button", "aria-label": label }, symbol("grip"));
  const around = () => {
    const row = box.closest("li"), rows = [...row.parentElement.children];
    return { row, rows, from: rows.indexOf(row) };
  };
  box.addEventListener("keydown", (e) => {
    const { rows, from } = around(), to = from + ({ ArrowUp: -1, ArrowDown: 1 }[e.key] ?? 0);
    if (to === from) return;
    e.preventDefault();
    if (to >= 0 && to < rows.length) onmove(from, to);
  });
  box.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    const { row, rows, from } = around(), places = rows.map((r) => [r.offsetTop, r.offsetHeight]), start = e.clientY + scrollY, [top, height] = places[from];
    let to = from;
    const move = ({ clientY }) => {
      const first = places[0][0], [last, high] = places.at(-1), far = Math.min(Math.max(clientY + scrollY - start, first - top), last + high - height - top);
      const passed = places.filter(([y, h], i) => (i < from ? top + far < y + h / 2 : i > from && top + far + height > y + h / 2));
      to = from + Math.sign(far) * passed.length;
      row.style.setProperty("--far", `${far}px`);
      rows.forEach((r, i) => i !== from && r.style.setProperty("--far", `${i > from && i <= to ? -height : i < from && i >= to ? height : 0}px`));
    };
    const end = (event) => {
      for (const [name, listener] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) box.removeEventListener(name, listener);
      row.parentElement.classList.remove("sorting");
      row.classList.remove("held");
      rows.forEach((r) => r.style.removeProperty("--far"));
      if (event.type === "pointerup" && to !== from) onmove(from, to);
    };
    box.setPointerCapture(e.pointerId);
    row.parentElement.classList.add("sorting");
    row.classList.add("held");
    for (const [name, listener] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) box.addEventListener(name, listener);
  });
  return box;
}

// ---------- Actions ----------

/** kind: "primary", "plain" or "danger". While onclick runs, the button shows that and takes no second press. */
export function button(words, onclick, { kind = "plain", icon, large, label } = {}) {
  const box = el(`button.button.${kind}${large ? ".large" : ""}`, { type: "button", "aria-label": label }, icon && symbol(icon), words && el("span", null, words));
  box.addEventListener("click", async () => {
    if (box.ariaBusy === "true") return; // not «disabled»: that would throw the focus away
    const slow = setTimeout(() => box.classList.add("busy"), 150); // what is quicker needs no sign
    box.ariaBusy = "true";
    try {
      await onclick();
    } catch (error) {
      complain(error);
    }
    clearTimeout(slow);
    box.ariaBusy = null;
    box.classList.remove("busy");
  });
  return box;
}

/** A bar for work that takes longer. value from 0 to 1, or null if nobody knows how long. */
export function progress({ label, value = null }) {
  return el("progress", { "aria-label": label, value, max: 1 });
}

export const spinner = (label = say("loading")) => el("span.spinner", { role: "img", "aria-label": label });

/** A large sign with a title at the top of a page. */
export function hero({ icon, colour, title, note, id }, ...more) {
  return el("section.hero", { "data-row": id }, tile(icon, colour), el("h2", { tabindex: -1 }, title), note && el("p", null, note), ...more);
}

/** What a page shows when there is nothing to show. */
export function empty({ action, ...about }) {
  const box = hero(about, action);
  box.className = "empty";
  return box;
}

// ---------- In front of the page ----------

/** Opens a sheet and returns what close(value) was given, or null after Escape. buttons(close) returns the buttons. Enter in a field presses the blue one. */
export function sheet({ title, note, content, buttons }) {
  return new Promise((done) => {
    const name = fresh("sheet"), text = note && fresh("sheet");
    const close = (value) => {
      done(value); // at once, not with the event below: until then, the next press would still meet the old page
      box.close();
    };
    const box = el("dialog", { "aria-labelledby": name, "aria-describedby": text, closedby: "closerequest" },
      el("h2", { id: name }, title), note && el("p", { id: text }, note), content, el("div.buttons", null, buttons(close)));
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || !e.target.matches(".field")) return;
      e.preventDefault();
      box.querySelector(".button.primary").click();
    });
    box.addEventListener("close", () => {
      done(null); // closed by the person, for example with Esc
      setTimeout(() => box.remove(), 400); // after its way out
    });
    document.body.append(box);
    box.showModal();
    (box.querySelector(".field") ?? box.querySelector(".button.primary"))?.focus(); // not in a question before something final: there, Enter keeps things as they are
  });
}

/** Asks before something that cannot be undone. Resolves to true or false. */
export async function confirm({ title, note, yes, kind = "danger" }) {
  return Boolean(await sheet({ title, note, buttons: (close) => [
    button(say("cancel"), () => close(false)),
    button(yes, () => close(true), { kind }),
  ] }));
}

let toasts;

/** A short message that goes away by itself. */
export function toast(words, { icon = "check", bad = false, detail } = {}) {
  toasts ??= document.body.appendChild(el("div.toasts", { role: "status", popover: "manual" }));
  toasts.hidePopover(); // to the front again, over a sheet
  toasts.showPopover();
  const box = el(bad ? "div.toast.bad" : "div.toast", null, symbol(icon), el("span", null, words, detail && el("small", null, detail)));
  toasts.append(box);
  setTimeout(() => box.classList.add("gone"), bad ? 8000 : 3000);
  setTimeout(() => box.remove(), bad ? 8400 : 3400);
}

/** Says what went wrong in words for people, with the code for whoever helps them. */
export function complain(error) {
  if (error.name === "AbortError") return;
  if (!error.code) throw error; // a mistake in the studio itself: the console shows where
  toast(known(error.code) ? say(error.code, error.detail) : say("failed"), { icon: "alert", bad: true, detail: known(error.code) ? "" : error.message });
}
