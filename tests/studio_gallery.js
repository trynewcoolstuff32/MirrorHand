// SPDX-License-Identifier: FSL-1.1-MIT
/** A page with every control, for test_studio_page.py. What the controls send is in window.sent; window.refuse lets MirrorHand say no. */

import { button, chips, confirm, empty, field, fold, grip, group, hero, progress, row, segmented, select, sheet, shortcut, slider, spinner, stepper, tiles, toast, toggle } from "../controls.js";
import { add, el } from "../dom.js";
import { Failure } from "../server.js";
import { symbol } from "../symbols.js";

window.sent = [];

const send = (name) => async (value) => {
  window.sent.push([name, value]);
  if (window.refuse) throw new Failure("NO_BLUETOOTH", "the adapter is off");
};
const minutes = (n) => (n ? `${n} min` : "Never");

/** Three rows that can be moved. */
function order(names = ["One", "Two", "Three"]) {
  const list = el("ol", { role: "list" }, names.map((name) => el("li.row", null, el("span.words", null, name), grip({ label: `Move ${name}`, onmove: (from, to) => {
    const next = names.toSpliced(from, 1).toSpliced(to, 0, names[from]);
    window.sent.push(["order", next.join(" ")]);
    const fresh = order(next);
    list.replaceWith(fresh);
    fresh.querySelectorAll(".grip")[to].focus();
  } }))));
  return list;
}

export default {
  id: "example",
  icon: "sound",
  colour: "pink",

  show({ body }) {
    const work = () => new Promise((done) => (window.finish = done));
    add(body,
      hero({ icon: "shield", colour: "green", title: "All Is Well", note: "A large sign at the top of a page." }, button("Large", work, { kind: "primary", large: true })),
      group({ title: "Values", note: "A remark below the card." },
        row({ title: "Toggle", note: "With a remark", icon: "sun", colour: "orange" }, toggle({ value: true, onchange: send("toggle") })),
        row({ title: "Segmented" }, segmented({ value: "ask", options: [["ask", "Ask"], ["allow", "Allow"], ["never", "Never"]], onchange: send("segmented") })),
        row({ title: "Select" }, select({ value: 2, options: [[1, "First"], [2, "Second"], [3, "Third"]], onchange: send("select") })),
        row({ title: "Stepper" }, stepper({ value: 10, min: 0, max: 60, step: 5, words: minutes, onchange: send("stepper") })),
        row({ title: "Slider", wide: true }, slider({ value: 40, min: 0, max: 100, step: 10, words: (n) => `${n} %`, onchange: send("slider") })),
        row({ title: "Shortcut" }, shortcut({ value: "Ctrl+1", onchange: send("shortcut") })),
        row({ title: "Field", wide: true }, field({ value: "Text", hint: "Example" })),
        row({ title: "Chips", wide: true }, chips({ value: ["a", "c"], options: [["a", "Mo", "Monday"], ["b", "Tu", "Tuesday"], ["c", "We", "Wednesday"]], onchange: send("chips") })),
        row({ title: "Tiles", wide: true }, tiles({
          value: "b", onchange: send("tiles"),
          options: [["a", "Fast", "1080 px", symbol("play")], ["b", "Balanced", "1440 px", symbol("picture")], ["c", "Sharp", "1800 px", symbol("sun")]],
        }))),
      group({ title: "Rows" },
        row({ title: "Leads somewhere", value: "Value", href: "#/overview" }),
        row({ title: "Does something", onclick: () => window.sent.push(["row", true]) }),
        row({ title: "Working" }, spinner()),
        el("div.row", null, progress({ label: "Known", value: 0.4 })),
        el("div.row", null, progress({ label: "Unknown" }))),
      group({ title: "Order" }, order()),
      group({ title: "Nothing in It" }, null, false),
      fold({ title: "Folded", value: "2 of 2" }, row({ title: "Inside" }), row({ title: "Below", value: "Value" })),
      el("div.buttons", null,
        button("Plain", work, { icon: "refresh" }),
        button("Fails", send("button")),
        button("Ask", async () => window.sent.push(["confirm", await confirm({ title: "Remove it?", note: "This cannot be undone.", yes: "Remove" })]), { kind: "danger" }),
        button("Sheet", async () => window.sent.push(["sheet", await sheet({
          title: "A sheet", content: el("input", { "aria-label": "Name" }), buttons: (close) => [button("Close", () => close("closed"), { kind: "primary" })],
        })])),
        button("Toast", () => toast("Done.", { detail: "In 3 s." }))),
      empty({ icon: "bell", colour: "red", title: "Nothing Here", note: "Not yet.", action: button("Try", () => {}) }));
  },
};
