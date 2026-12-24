// SPDX-License-Identifier: FSL-1.1-MIT
/** The AI programs on this PC, and which of them may use the iPhone. */

import { button, empty, group, row } from "../controls.js";
import { add, el } from "../dom.js";
import { call } from "../server.js";
import { either, explain, say } from "../words.js";

export default {
  id: "clients",
  icon: "spark",
  colour: "purple",
  find: ["programs"],

  async show({ body, signal }) {
    const place = el("div"), changed = new Set(); // ids of programs that notice only after a new start
    const show = ({ clients }) => place.replaceChildren(...list(clients, changed, change));
    const change = ({ id }, action) => async () => {
      const answer = await call(`POST /v1/clients/${encodeURIComponent(id)}/${action}`, {}, signal);
      changed.add(id);
      show(answer);
      place.querySelector(`[data-row="${CSS.escape(`client.${id}`)}"] button`).focus(); // the button that was pressed is gone
    };
    show(await call("GET /v1/clients", null, signal));
    body.append(place);
  },
};

function list(clients, changed, change) {
  const here = clients.filter((c) => c.installed), names = clients.filter((c) => !c.installed).map((c) => c.name).join(", ");
  if (!here.length) return [empty({ icon: "spark", colour: "purple", title: say("programs.none"), note: say("programs.none.note", names) })];
  return [
    group({ title: say("programs"), note: say("programs.note"), id: "programs" }, here.map((c) => program(c, changed.has(c.id), change))),
    ...(names ? [group({ title: say("programs.missing") }, el("p.row.dim", null, names))] : []),
  ];
}

function program(client, changed, change) {
  const { id, name, connected, outdated, problem, restart, note } = client;
  const about = el("span"), [words, detail] = explain(problem);
  add(about,
    el("span.state", { "data-state": problem || outdated ? "approval" : connected ? "ready" : "offline" },
      say(problem ? "client.problem" : outdated ? "client.outdated" : connected ? "client.connected" : "client.open")),
    changed && [". ", el("strong", null, either(restart))],
    words && el("span.line.bad", null, words),
    detail && el("span.line", null, detail),
    note && el("span.line", null, either(note)));
  const [press, action, kind] = problem ? ["again", "connect"] : outdated ? ["client.renew", "connect", "primary"]
    : connected ? ["client.disconnect", "disconnect"] : ["client.connect", "connect"];
  return row({ id: `client.${id}`, title: name, note: about, icon: "spark", colour: connected ? "purple" : "grey" },
    button(say(press), change(client, action), { kind, label: `${say(press)}: ${name}` }));
}
