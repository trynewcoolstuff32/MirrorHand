// SPDX-License-Identifier: FSL-1.1-MIT
/** What the AIs have used and how quick the iPhone was: of the newest sessions, and of one at #/usage/<id>. */

import { chart, median } from "../charts.js";
import { empty, group, row } from "../controls.js";
import { add, el } from "../dom.js";
import { call, missing } from "../server.js";
import { actor, duration, facts, moment, number, say, when } from "../words.js";

const NEWEST = 14; // sessions in the charts
const DELAYS = ["touch", "change", "still"]; // in the order in which they happen

export default {
  id: "usage",
  icon: "bars",
  colour: "green",
  find: ["tokens.session", "speed", "sessions"],
  show: (page) => (page.rest ? one(page) : all(page)),
};

async function all({ body, signal }) {
  const { sessions } = await call("GET /v1/sessions", null, signal);
  if (!sessions.length) return body.append(empty({ icon: "bars", colour: "green", title: say("sessions.none"), note: say("sessions.none.note") }));
  const newest = sessions.slice(0, NEWEST).reverse(), name = (s) => `${titled(s)}, ${when(s.started)}`;
  const steps = await Promise.all(newest.map((s) => load(s.id, signal).then((whole) => whole?.steps ?? [])));
  const ends = newest.length > 1 ? [when(newest[0].started), when(newest.at(-1).started)] : [when(newest[0].started)];
  add(body,
    tokens("tokens.session", newest.map((s) => ({ name: name(s), values: [s.tokens || null] })), ends),
    speed(newest.map((s, i) => ({ name: name(s), values: DELAYS.map((d) => median(steps[i].map(({ delays }) => delays?.[d]))) })), ends),
    group({ title: say("sessions"), id: "sessions" }, sessions.map((s) => session(s))));
}

async function one({ body, name, rest, signal }) {
  const whole = await load(rest, signal);
  if (!whole) return body.append(empty({ icon: "bars", title: say("session.gone") }));
  const { started, seconds, who, steps } = whole, ends = steps.length > 1 ? ["1", number(steps.length)] : ["1"];
  const items = (values) => steps.map((s, i) => ({ name: `${i + 1}. ${s.step}`, values: values(s) }));
  name(titled(whole));
  add(body,
    el("p.subtitle", null, facts(names(who), when(started), duration(seconds), say("tokens", steps.reduce((sum, s) => sum + (s.tokens ?? 0), 0)))),
    tokens("tokens.step", items((s) => [s.tokens || null]), ends),
    speed(items(({ delays }) => DELAYS.map((d) => delays?.[d])), ends),
    !missing.has("history") && group({}, row({ title: say("replay"), icon: "history", colour: "teal", href: `#/history/${encodeURIComponent(rest)}` })),
    group({ title: say("steps", steps.length) }, el("ol.long", { role: "list" }, steps.map((s) => el("li.row", null, ...line(s))))));
}

/** One session with its steps, or null: MirrorHand throws the oldest away. */
const load = (id, signal) => call(`GET /v1/sessions/${encodeURIComponent(id)}`, null, signal).catch((error) => {
  if (error.code !== "NO_SESSION") throw error;
  return null;
});

const tokens = (id, items, ends) => chart({ id, title: say(id), note: say("tokens.note"), items, series: [{ name: "", words: number }], ends });

const speed = (items, ends) => chart({ id: "speed", title: say("speed"), note: say("speed.note"), items, series: DELAYS.map((d) => ({ name: say(`speed.${d}`), words: moment })), ends });

function line({ step, ms, tokens: used, delays, error }) {
  const said = facts(used && say("tokens", used), ...DELAYS.map((d) => delays?.[d] != null && `${say(`speed.${d}`)} ${moment(delays[d])}`));
  return [el("span.words", null, el("span.title", null, step), el("span.note", null, said, error && el("span.line.bad", null, error.join(" ")))),
    ms != null && el("span.value", null, moment(ms))];
}

export const names = (who) => who.map(actor).join(", ");
const own = ({ who }) => who.every((w) => w === "human");
const alone = ({ who }) => who.length === 1 && actor(who[0]) !== who[0]; // without an AI
export const titled = (s) => s.title || (own(s) ? say("session.own") : alone(s) ? names(s.who) : say("session.by", names(s.who)));

/** The line of one session. It leads to what it has used, or to the page «history». */
export function session(s, page = "usage", time = when) {
  return row({
    icon: own(s) ? "person" : alone(s) ? "flow" : "spark", colour: own(s) ? "purple" : alone(s) ? "indigo" : "blue", href: `#/${page}/${encodeURIComponent(s.id)}`, title: titled(s),
    note: facts(time(s.started), duration(s.seconds), s.failed && say("errors", s.failed)), value: say("steps", s.steps),
  });
}
