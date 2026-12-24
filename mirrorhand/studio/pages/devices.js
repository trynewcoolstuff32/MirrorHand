// SPDX-License-Identifier: FSL-1.1-MIT
/** The iPhones that MirrorHand knows, and one of them at #/devices/<id>. */

import { button, confirm, empty, group, row, select, toast } from "../controls.js";
import { el } from "../dom.js";
import { call } from "../server.js";
import { symbol } from "../symbols.js";
import { say, when } from "../words.js";

export default {
  id: "devices",
  icon: "phone",
  colour: "dark",
  find: ["mine", "connect"],

  async show(page) {
    const { devices, layouts } = await call("GET /v1/devices", null, page.signal);
    if (page.rest) return one(page, devices.find((d) => d.id === page.rest), layouts);
    const list = el("div");
    page.body.append(list, connect("connect.more"));
    page.watch(({ status }) => list.replaceChildren(group({ title: say("mine"), id: "mine" },
      ...devices.map((d) => row({
        icon: "phone", colour: d.active ? "dark" : "grey", title: d.name, note: d.model_name, value: connected(d, status), href: `#/devices/${encodeURIComponent(d.id)}`,
      })),
      !devices.length && el("p.row.dim", null, say("mine.none")))));
  },
};

/** Only the iPhone in use can be connected. */
const connected = ({ active }, { state }) => el("span.state", { "data-state": active ? state : "offline" }, say(active ? `state.${state}` : "state.offline"));

/** The form of an iPhone for the CSS. Nobody knows that of a model that is newer than this MirrorHand: then it looks like the others. */
export function shape({ points: [width, height] = [393, 852], radius } = {}) {
  return { "--ratio": width / height, "--corner": radius == null ? 0.13 : radius / width };
}

function one({ body, name, watch }, device, layouts) {
  if (!device) return body.append(empty({ icon: "phone", title: say("device.gone") }));
  const { id, model, model_name, displays: [display], last, active } = device, line = `/v1/devices/${encodeURIComponent(id)}`;
  name(device.name);
  const state = el("div"), phone = el("figure.iphone.small", { style: shape(display) }, el("div.screen", null, symbol("phone")));
  watch(({ status }) => state.replaceChildren(connected(device, status)));
  const forget = async () => {
    if (!(await confirm({ title: say("device.forget.ask", device.name), note: say("device.forget.note"), yes: say("device.forget") }))) return;
    await call(`DELETE ${line}`);
    location.hash = "#/devices";
    toast(say("device.forgotten"));
  };
  const use = async () => {
    await call(`PUT ${line}`, { active: true });
    location.hash = "#/devices";
    toast(say("device.used", device.name));
  };
  body.append(
    el("div.portrait", null, phone, state),
    group({},
      row({ id: "layout" }, select({ value: device.layout, options: layouts.map((l) => [l.id, l.name]), onchange: (layout) => call(`PUT ${line}`, { layout }) })),
      (model_name || model) && row({ title: say("device.model"), value: model_name || model }),
      display && row({ title: say("device.display"), value: display.pixels.join(" × ") }),
      row({ title: say("device.last"), value: when(last) })),
    el("div.buttons", null, active || button(say("device.use"), use, { kind: "primary" }), button(say("device.forget"), forget, { kind: "danger" })));
}

/** How to get an iPhone onto this PC. */
export function connect(title = "connect") {
  return group({ title: say(title), id: "connect" }, ...[1, 2, 3].map((n) =>
    el("div.row", null, el("span.count", { "aria-hidden": "true" }, String(n)),
      el("span.words", null, el("span.title", null, say(`connect.${n}`)), el("span.note", null, say(`connect.${n}.note`))))),
    row({ title: say("connect.help"), href: "#/doctor", value: say("doctor") }));
}
