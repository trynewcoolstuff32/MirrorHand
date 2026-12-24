// SPDX-License-Identifier: FSL-1.1-MIT
/** What has happened on the iPhone: all sessions, and one at #/history/<id> step by step, beside another one, or as a draft for a bug report. */

import { button, empty, field, group, row, sheet, spinner, toast, toggle } from "../controls.js";
import { add, el } from "../dom.js";
import { address, call } from "../server.js";
import { clock, day, duration, facts, say, when } from "../words.js";
import { names, session, titled } from "./usage.js";

const CHOICES = 30; // sessions to compare with

export default {
  id: "history",
  icon: "history",
  colour: "teal",
  needs: "GET /v1/sessions/none/replay",
  show: (page) => (page.rest ? one(page) : all(page)),
};

async function all({ body, signal }) {
  const { sessions } = await call("GET /v1/sessions", null, signal);
  if (!sessions.length) return body.append(empty({ icon: "history", colour: "teal", title: say("sessions.none"), note: say("sessions.none.note") }));
  const days = Object.entries(Object.groupBy(sessions, (s) => day(s.started)));
  body.append(el("p.subtitle", null, say("history.note")), ...days.map(([title, some]) => group({ title }, some.map((s) => session(s, "history", clock)))));
}

async function one({ body, name, rest, query, signal }) {
  const { sessions } = await call("GET /v1/sessions", null, signal), found = (id) => sessions.find((s) => s.id === id);
  const now = found(rest), other = found(query.get("with"));
  if (!now) return body.append(empty({ icon: "history", title: say("session.gone") }));
  const [earlier, later] = other?.started > now.started ? [now, other] : [other, now], here = `#/history/${encodeURIComponent(now.id)}`;
  const about = (s) => facts(names(s.who), when(s.started), duration(s.seconds), say("steps", s.steps), s.failed && say("errors", s.failed));
  name(titled(now));
  const waiting = el("div.waiting", null, spinner());
  const film = el("iframe", { // its own page without any rights: it shows texts from the iPhone
    title: say(other ? "compare" : "replay"), sandbox: "allow-scripts", onload: () => waiting.remove(),
    src: address(`/v1/sessions/${encodeURIComponent(later.id)}/replay${other ? `?reference=${encodeURIComponent(earlier.id)}` : ""}`),
  });
  add(body,
    el("p.subtitle", null, about(now), other && el("span.line", null, say("compare.to", facts(titled(other), when(other.started))))),
    el("div.buttons.top", null,
      other ? button(say("compare.end"), () => (location.hash = here), { icon: "cross" })
        : sessions.length > 1 && button(say("compare.with"), () => compare(now, sessions, here), { icon: "split" }),
      button(say("report"), () => report(now), { icon: "flag" })),
    el("div.replay", null, waiting, film),
    group({}, row({ title: say("usage"), icon: "bars", colour: "green", href: `#/usage/${encodeURIComponent(now.id)}` })));
}

/** Another run of the same task is what most people look for, so those come first. */
async function compare(now, sessions, here) {
  let choose;
  const same = (s) => titled(s) === titled(now);
  const others = sessions.filter((s) => s !== now).sort((a, b) => same(b) - same(a)).slice(0, CHOICES);
  const other = await sheet({
    title: say("compare.with"), note: say("compare.note"),
    content: el("div.choices", null, group({}, others.map((s) => row({ title: titled(s), note: facts(when(s.started), say("steps", s.steps)), onclick: () => choose(s) })))),
    buttons: (close) => {
      choose = close;
      return button(say("cancel"), () => close(null));
    },
  });
  if (other) location.hash = `${here}?with=${encodeURIComponent(other.id)}`;
}

/** Writes the draft on this PC. The person reads it and decides where it goes. */
async function report(now) {
  const title = field({ hint: say("report.title.hint") }), film = toggle({ value: false, onchange: () => {} });
  const make = (close) => async () => close(await call("POST /v1/report", { title: title.value.trim(), session: now.id, video: film.checked }));
  const made = await sheet({
    title: say("report"), note: say("report.about"), content: group({}, row({ id: "report.title", wide: true }, title), row({ id: "report.film" }, film)),
    buttons: (close) => [button(say("cancel"), () => close(null)), button(say("report.make"), make(close), { kind: "primary" })],
  });
  if (!made) return;
  const copy = async () => {
    await navigator.clipboard.writeText(made.text);
    toast(say("copied"));
  };
  await sheet({
    title: made.title, note: say("report.made"), content: el("pre.selectable.draft", { tabindex: 0 }, made.text),
    buttons: (close) => [button(say("done"), () => close(true)), button(say("report.show"), () => call(`POST /v1/report/${encodeURIComponent(made.id)}/show`, {}), { icon: "folder" }),
      button(say("copy"), copy, { kind: "primary", icon: "copy" })],
  });
}
