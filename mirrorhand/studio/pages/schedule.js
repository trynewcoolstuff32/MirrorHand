// SPDX-License-Identifier: FSL-1.1-MIT
/** When a skill runs by itself: a card on its page. A MirrorHand that keeps no schedule shows none. */

import { button, chips, field, group, row, segmented, select, sheet, toggle } from "../controls.js";
import { el } from "../dom.js";
import { call } from "../server.js";
import { SECRET } from "../steps.js";
import { symbol } from "../symbols.js";
import { duration, explain, LOCALE, say, when } from "../words.js";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const EVERY = [5, 10, 15, 30, 60, 120, 240, 480, 720, 1440]; // minutes

const weekday = (day, width) => new Intl.DateTimeFormat(LOCALE, { weekday: width, timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + DAYS.indexOf(day))); // that was a Monday
const clock = (at) => new Intl.DateTimeFormat(LOCALE, { hour: "numeric", minute: "2-digit", timeZone: "UTC" }).format(new Date(`2024-01-01T${at}:00Z`));

/** When this skill runs by itself the next time, in s since 1970, or null. */
export function planned(found, name) {
  const times = (found?.schedule ?? []).filter((p) => p.skill === name && p.next).map((p) => p.next);
  return times.length ? Math.min(...times) : null;
}

export function plan(skill, found) {
  if (!found) return null;
  const box = el("div");
  const show = ({ schedule }) => {
    const secret = Object.keys(skill.inputs).some((name) => SECRET.test(name));
    const more = secret ? row({ icon: "clock", colour: "grey", title: say("plan.none"), note: say("plan.none.note") }) : !skill.problem && el("button.row", { type: "button", onclick: () => arrange(skill).then((answer) => answer && show(answer)) },
      el("span.add", null, symbol("plus")), el("span.words", null, el("span.title", null, say("plan.add"))));
    box.replaceChildren(group({ title: say("plan"), note: !secret && say("plan.note") }, schedule.filter((p) => p.skill === skill.name).map((p) => entry(p, skill, show)), more) ?? "");
  };
  show(found);
  return box;
}

function entry(p, skill, show) {
  const change = async () => {
    const answer = await arrange(skill, p);
    if (answer) show(answer);
  };
  return row({ icon: "clock", colour: p.on ? "orange" : "grey", title: times(p), note: [p.next && el("span.line", null, say("plan.next", when(p.next))), p.last && el("span.line", null, last(p.last))] },
    button(say("change"), change, { label: say("change.what", times(p)) }), toggle({ value: p.on, onchange: async (on) => show(await call(`PUT ${request(p)}`, { on })) }));
}

const request = ({ id }) => `/v1/schedule/${encodeURIComponent(id)}`;

/** «Mon, Fri, 07:30» or «Every 30 min, On Weekdays». */
function times({ at, days, every }) {
  const all = days.length === 0 || days.length === DAYS.length, week = days.join() === DAYS.slice(0, 5).join();
  const on = all ? "" : week ? say("plan.weekdays") : DAYS.filter((d) => days.includes(d)).map((d) => weekday(d, "short")).join(", ");
  return (at ? [on || say("plan.daily"), clock(at)] : [say("plan.every", duration(60 * every)), on]).filter(Boolean).join(", ");
}

function last({ code, text, time }) {
  if (!code) return say("plan.done", when(time));
  const [words, more] = code === "MISSED" ? [text, ""] : explain(`${code} ${text}`);
  return `${say(code === "MISSED" ? "plan.missed" : "plan.failed", when(time))} ${[words, more].filter(Boolean).join(" ")}`;
}

/** Asks when. Resolves to the new schedule, or to null. */
function arrange(skill, old) {
  const now = { at: "07:00", days: [], every: 0, inputs: {}, ...old }, time = field({ type: "time", value: now.at || "07:00" });
  const days = chips({ label: say("plan.days"), value: now.days.length ? now.days : DAYS, options: DAYS.map((d) => [d, weekday(d, "short"), weekday(d, "long")]), onchange: (chosen) => (now.days = chosen.length === DAYS.length ? [] : chosen) });
  const every = [...new Set([...EVERY, now.every || 30])].sort((a, b) => a - b), fields = el("div");
  const inputs = Object.entries(skill.inputs).map(([name, about]) => [name, about, field({ value: now.inputs[name] })]);
  const show = () => fields.replaceChildren(group({},
    now.every ? row({ title: say("plan.each") }, select({ value: now.every, options: every.map((n) => [n, duration(60 * n)]), onchange: (n) => (now.every = n) })) : row({ title: say("plan.time") }, time),
    row({ title: say("plan.days"), wide: true }, days), inputs.map(([name, about, box]) => row({ title: name, note: about, wide: true }, box))));
  const kind = segmented({ label: say("plan"), value: now.every ? "every" : "at", options: [["at", say("plan.at")], ["every", say("plan.again")]], onchange: (value) => {
    now.every = value === "every" ? 30 : 0;
    show();
  } });
  const save = (close) => async () => {
    const open = [...fields.querySelectorAll(".field")].find((box) => !box.value.trim());
    if (open) return open.focus();
    if (!days.querySelector(":checked")) return days.querySelector("input").focus(); // for MirrorHand, no day would mean every day
    const wish = { at: now.every ? "" : time.value, days: now.days, every: now.every, inputs: Object.fromEntries(inputs.map(([name, , box]) => [name, box.value])) };
    close(await call(old ? `PUT ${request(old)}` : "POST /v1/schedule", old ? wish : { skill: skill.name, ...wish }));
  };
  show();
  return sheet({ title: say(old ? "plan.change" : "plan.add"), content: el("div", null, kind, fields), buttons: (close) => [
    old ? button(say("plan.delete"), async () => close(await call(`DELETE ${request(old)}`)), { kind: "danger" }) : button(say("cancel"), () => close(null)),
    button(say("done"), save(close), { kind: "primary" }),
  ] });
}
