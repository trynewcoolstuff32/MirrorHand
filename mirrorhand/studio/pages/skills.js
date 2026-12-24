// SPDX-License-Identifier: FSL-1.1-MIT
/** Flows that MirrorHand runs by itself: all of them with the recorder, and one at #/skills/<name> with its editor. */

import { button, complain, confirm, empty, field, fold, grip, group, row, segmented, select, sheet, stepper, tile, toast, toggle } from "../controls.js";
import { add, el } from "../dom.js";
import { call, maybe, missing } from "../server.js";
import * as steps from "../steps.js";
import { symbol } from "../symbols.js";
import { translated } from "../starter.js";
import { actor, doing, explain, say, when } from "../words.js";
import { question } from "./overview.js";
import { plan, planned } from "./schedule.js";

export default {
  id: "skills",
  icon: "flow",
  colour: "indigo",
  needs: "GET /v1/skills",
  find: ["teach", "skills.mine", "skills.included"],
  show: (page) => (page.rest ? one(page) : all(page)),
};

const address = (name) => `#/skills/${encodeURIComponent(name)}`;
const request = (name) => `/v1/skills/${encodeURIComponent(name)}`;

/** Whether it touches more than the view, as a quiet sign. Only those that come with MirrorHand say so. */
const sign = ({ does }) => el("span.sign", null, symbol(does === "reads" ? "eye" : "pencil"), say(`skill.${does}`));
const unchecked = ({ checked }) => !checked || checked === "no";

// ---------- All of them, and the recorder ----------

async function all({ body, signal, watch }) {
  const top = el("div"), list = el("div");
  const load = async () => {
    const [{ skills }, schedule] = await Promise.all([call("GET /v1/skills", null, signal), maybe("GET /v1/schedule", signal)]);
    const [mine, included] = [false, true].map((bundled) => skills.map(translated).filter((s) => Boolean(s.bundled) === bundled));
    const lines = (some) => some.map((s) => line(s, planned(schedule, s.name))), open = included.filter(unchecked).length;
    add(list, list.replaceChildren(), group({ title: say("skills.mine"), id: "skills.mine" }, lines(mine)),
      group({ title: say("skills.included"), id: "skills.included", note: open > 0 && say("skills.unchecked", open, included.length) }, lines(included)));
    top.replaceChildren(mine.length ? teach() : empty({ id: "teach skills.mine", icon: "flow", colour: "indigo", title: say("skills.none"), note: say("skills.none.note"), action: button(say("teach"), begin, { kind: "primary", large: true, icon: "record" }) }));
  };
  await load();
  const recorder = el("div");
  body.append(recorder, top, list);
  watch(({ status }, before) => {
    const now = status?.recording, was = before.status?.recording;
    if (now?.started === was?.started) return;
    recorder.replaceChildren(...(now ? [recording(now)] : []));
    top.hidden = Boolean(now);
    if (was && !now) load().catch(complain); // finished, perhaps in the window with the iPhone
  });
}

function line(skill, next) {
  const { name, title, description, steps: count, problem, draft, bundled } = skill;
  return row({
    icon: problem ? "alert" : draft ? "record" : "flow", colour: problem ? "orange" : draft ? "red" : "indigo", title: title || name, href: address(name),
    note: problem ? say("skill.problem") : draft ? say("skill.draft") : description,
    value: next ? el("span.next", null, symbol("clock"), when(next)) : bundled ? sign(skill) : say("steps", count),
  });
}

const teach = () => group({}, row({ id: "teach", icon: "record", colour: "red" }, button(say("teach.start"), begin, { kind: "primary", label: say("teach") })));

/** Says how it works before it begins: afterwards the person looks at the iPhone and no longer here. */
async function begin() {
  const go = await sheet({
    title: say("teach"), content: el("ol.steps", null, [1, 2, 3].map((n) => el("li", null, say(`teach.${n}`)))),
    buttons: (close) => [button(say("cancel"), () => close(false)), button(say("teach.start"), () => close(true), { kind: "primary", icon: "record" })],
  });
  if (go) await call("POST /v1/record/start", {});
}

function recording({ started }) {
  const time = el("span.clock"), show = () => {
    const seconds = Math.max(0, Math.floor(Date.now() / 1000 - started));
    time.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  };
  const timer = setInterval(() => (time.isConnected ? show() : clearInterval(timer)), 1000);
  show();
  const cancel = async () => (await confirm({ title: say("teach.cancel.ask"), yes: say("teach.cancel") })) && call("POST /v1/record/cancel", {});
  return el("section.now.records", null, tile("record", "red"), el("div", null, el("h2", null, say("teach.on"), " ", time), el("p", null, say("teach.on.note"))),
    el("div.buttons", null, button(say("teach.cancel"), cancel), button(say("teach.done"), finish, { kind: "primary" })));
}

async function finish() {
  const title = field({ hint: say("skill.title.hint") }), about = field({ hint: say("skill.about.hint") });
  const save = (close) => async () => {
    if (!title.value.trim()) return title.focus();
    try {
      close(await call("POST /v1/record/stop", { name: title.value.trim(), description: about.value.trim() }));
    } catch (error) {
      if (error.code !== "BAD_SKILL" || (await call("GET /v1/status")).recording) throw error; // such as a name that is taken: the recording goes on
      close(null);
      toast(say("teach.nothing"), { icon: "alert", bad: true });
    }
  };
  const skill = await sheet({
    title: say("teach.name"), content: group({}, row({ title: say("skill.title"), wide: true }, title), row({ title: say("skill.about"), wide: true }, about)),
    buttons: (close) => [button(say("cancel"), () => close(null)), button(say("next"), save(close), { kind: "primary" })],
  });
  if (skill) location.hash = address(skill.name);
}

// ---------- One of them ----------

let run = null; // { name, title, trial, inputs, stop, answer }: what is running or has just ended. It goes on while the person looks at another page
let page = null; // { name, refresh } of the skill that somebody is looking at
const kept = new Map(); // name: steps that somebody has changed and not saved yet

async function one({ body, name, rest, signal, watch }) {
  const gone = (error) => {
    if (error.code !== "NO_SKILL") throw error;
  };
  const load = async (name) => translated(await call(`GET ${request(name)}`, null, signal));
  let skill = await load(rest).catch(gone);
  if (!skill) return body.append(empty({ icon: "flow", title: say("skill.gone") }));
  const schedule = await maybe("GET /v1/schedule", signal);
  const about = el("p.subtitle"), origin = el("p.origin"), asks = el("div"), top = el("div"), list = el("div"), more = el("div");
  const show = () => {
    const file = steps.open(skill.text), changed = kept.get(skill.name), title = skill.title || skill.name;
    name(title);
    about.textContent = skill.description;
    origin.hidden = !skill.bundled;
    if (skill.bundled) origin.replaceChildren(say("skills.included"), " · ", sign(skill), " · ", unchecked(skill) ? say("skill.unchecked") : say("skill.checked", skill.checked));
    add(top, top.replaceChildren(), ...state(skill, file, edit));
    list.replaceChildren(...(changed ? editor(skill, file, changed, show, save) : shown(file, stoppedAt(skill, file))));
    add(more, more.replaceChildren(),
      !changed && !skill.draft && plan(skill, schedule),
      !changed && fold({ title: say("skill.file"), value: "SKILL.md" }, el("pre.selectable", { tabindex: 0 }, skill.text)),
      !changed && !skill.bundled && last(say(skill.draft ? "teach.cancel" : "skill.delete"), remove));
  };
  const edit = () => {
    kept.set(skill.name, steps.open(skill.text).steps);
    show();
  };
  const save = async (text) => {
    await call(`PUT ${request(skill.name)}`, { text });
    const { bundled } = skill;
    skill = await load(skill.name);
    kept.delete(skill.name);
    if (run?.name === skill.name) run = null; // its step numbers belong to the old file
    show();
    toast(say(bundled ? "skill.copied" : "saved"));
  };
  const remove = async () => {
    if (!(await confirm({ title: say("skill.delete.ask", skill.title || skill.name), note: say(skill.draft ? "skill.draft.note" : "skill.delete.note"), yes: say(skill.draft ? "teach.cancel" : "skill.delete") }))) return;
    await call(`DELETE ${request(skill.name)}`);
    kept.delete(skill.name);
    location.hash = "#/skills";
  };
  page = { name: skill.name, refresh: async () => {
    if (run?.answer) skill = (await load(skill.name).catch(() => null)) ?? skill; // saved, if the trial went well
    if (!signal.aborted) show();
  } };
  signal.addEventListener("abort", () => {
    page = null; // the next one comes only after this
    if (run?.answer?.done) run = null; // seen
  });
  show();
  body.append(about, origin, asks, top, list, more);
  watch(({ status }, before) => {
    if (!status) return;
    const said = top.querySelector(".works"), { state, who, ask } = status;
    if (said) said.textContent = now(status, skill.name);
    if (ask?.id !== before.status?.ask?.id) asks.replaceChildren(...(ask && state === "approval" ? [question(who, ask)] : [])); // here, because this is where the person looks
  });
}

/** What the iPhone does during a run. */
function now(status, name) {
  const { who, step } = status, words = doing(status);
  if (!who || !step) return say("run.begins");
  return who === `Skill ${name}` ? words[0].toUpperCase() + words.slice(1) : `${actor(who)} ${words}`; // an AI may still have something to do
}

/** What cannot be undone stands at the end, alone and in red. */
function last(title, onclick) {
  const box = row({ title, onclick: () => onclick().catch(complain) });
  box.classList.add("final");
  return group({}, box);
}

const shown = (file, at) => [file && group({ title: say("steps", file.steps.length) }, el("ol", { role: "list" }, file.steps.map(({ line }, i) => {
  const { icon, colour, title, note } = steps.describe(line);
  return el(i === at ? "li.row.here" : "li.row", null, tile(icon, colour), el("span.words", null, el("span.title", null, pills(title)), note && el("span.note", null, note)));
})))].filter(Boolean);

/** Inputs such as {title} as what they are: places that somebody fills in. */
const pills = (words) => words.split(/(\{[^{}]+\})/).map((part, i) => (i % 2 ? el("span.pill", null, part.slice(1, -1)) : part));

// ---------- Run ----------

/** What it can do now: run, wait, or go on where it has stopped. */
function state(skill, file, onedit) {
  const { name, draft, problem } = skill, mine = run?.name === name ? run : null;
  if (mine && !mine.answer) return [works()];
  const start = async (more = {}, before) => {
    if (run && !run.answer) return toast(say("run.busy", run.title), { icon: "alert", bad: true }); // one iPhone, one hand
    const inputs = before ?? (await ask(skill));
    if (inputs) await begun(skill, { ...inputs, ...more });
  };
  const edit = file && button(say("edit"), onedit);
  if (problem) {
    const [words, more] = explain(problem);
    return [el("section.now", null, tile("alert", "orange"), el("div", null, el("h2", null, say("skill.problem")), el("p", null, words, more && el("small.line", null, more))), !kept.has(name) && edit)];
  }
  if (mine) return [ended(mine, skill, start, file?.steps[stoppedAt(skill, file)]), ...(kept.has(name) ? [] : [offer(mine), actions(edit, start, draft, mine, !missing.has("history") && replay(name))])].filter(Boolean);
  if (kept.has(name)) return [];
  return draft ? [el("section.now", null, tile("record", "red"), el("div", null, el("h2", null, say("trial.skill")), el("p", null, say("trial.skill.note")))), actions(edit, start, draft)] : [actions(edit, start)];
}

/** The place of the step where the last run has stopped, or -1. MirrorHand also counts the steps of skills inside this one: then nobody knows. */
function stoppedAt({ name }, file) {
  const { step, of } = run?.name === name && run.answer || {};
  return file && step && steps.count(file.steps) === of && file.steps.length === of ? step - 1 : -1;
}

function actions(edit, start, draft, mine, more) {
  const stopped = mine?.answer.step && mine.answer.code !== "ONLY_ONCE", words = say(stopped ? "run.over" : draft ? "trial.skill.start" : "run");
  return el("div.buttons.top", null, button(words, () => start(), { kind: stopped ? "plain" : "primary", large: true, icon: "play" }), edit, more); // after a stop, most people want to go on
}

/** Leads to what the last run has left in the journal: there one can see why it stopped. */
const replay = (name) => button(say("replay"), async () => {
  const { sessions } = await call("GET /v1/sessions"), last = sessions.find(({ who }) => who.includes(`Skill ${name}`));
  location.hash = last ? `#/history/${encodeURIComponent(last.id)}` : "#/history";
});

function works() {
  const { stop } = run;
  return el("section.now", null, el("span.tile.indigo", null, el("span.wave", null, el("i"), el("i"), el("i"), el("i"))),
    el("div", null, el("h2", null, say("runs")), el("p.works", null, say("run.begins"))), button(say("stop"), () => stop.abort(), { icon: "stop" }));
}

async function begun({ name, title, draft }, inputs) {
  const mine = (run = { name, title: title || name, trial: draft, inputs, stop: new AbortController(), answer: null });
  page?.refresh();
  try {
    mine.answer = await call(`POST ${request(name)}/run`, { inputs }, mine.stop.signal);
    const well = mine.answer.done || mine.answer.code === "ONLY_ONCE";
    if (page?.name !== name) toast(say(well ? "ran" : "ran.not", mine.title), well ? {} : { icon: "alert", bad: true });
  } catch (error) {
    if (run === mine) run = null;
    if (error.name !== "AbortError") throw error;
    toast(say("stopped"));
  } finally {
    page?.refresh();
  }
}

/** What came out, and how to go on. */
function ended({ answer, inputs, trial }, { title, name, draft }, start, stopped) {
  const { done, step, of, code, detail, sent, text } = answer;
  const card = (icon, colour, heading, ...more) => el("section.now", null, tile(icon, colour), el("div", null, el("h2", null, heading), ...more));
  const well = done || code === "ONLY_ONCE";
  if (well && draft) return card("record", "red", say("trial.skill.parts"), el("p", null, say("trial.skill.parts.note"))); // the person has skipped or repeated a step
  if (well) {
    const said = done ? text.split("\n").slice(1).join("\n").trim() : say("ONLY_ONCE"); // the first line says only that it is done
    return card("check", "green", say(trial ? "trial.skill.ok" : "ran", title || name), said && el("p.selectable", null, said));
  }
  const again = (at) => () => start({ start_at: at }, inputs);
  const [words, more] = explain(`${code} ${detail}`), here = [button(say(sent ? "run.again" : "run.here"), again(step), { kind: sent ? "plain" : "primary" })];
  if (step < of) here[sent ? "push" : "unshift"](button(say(sent ? "run.next" : "run.skip"), again(step + 1), { kind: sent ? "primary" : "plain" }));
  return add(card("alert", "orange", step ? say("run.stopped", step, of) : say("run.failed"),
    stopped && el("p.which", null, pills(steps.describe(stopped.line).title)), el("p", null, words, more && el("small.line", null, more)),
    sent && el("p", null, say("run.sent")), trial && el("p", null, say("trial.skill.bad"))), step && el("div.buttons", null, here));
}

/** Steps that were found although the app has changed. The file does so only if the person wants it. */
function offer({ answer }) {
  const { fixes } = answer;
  if (!fixes?.length) return null;
  const take = async () => {
    let copied = false;
    for (const name of new Set(fixes.map((f) => f.skill))) { // one of them may belong to a skill inside this one
      const { text, bundled } = await call(`GET ${request(name)}`), file = steps.open(text);
      copied ||= bundled;
      for (const { skill, old, new: now } of fixes) {
        const step = skill === name && file.steps.find(({ line }) => line === old);
        if (step) step.line = now;
      }
      await call(`PUT ${request(name)}`, { text: steps.close(file) });
    }
    answer.fixes = [];
    toast(say(copied ? "skill.copied" : "saved"));
    page?.refresh();
  };
  return el("section.now", null, tile("refresh", "blue"), el("div", null, el("h2", null, say("run.fixes")), el("p", null, say("run.fixes.note")),
    el("ul.fixes", { role: "list" }, fixes.map(({ old, new: now }) => {
      const [before, after] = [old, now].map((line) => steps.describe(line).title);
      return el("li", null, before !== after && [pills(before), " → "], pills(after));
    }))), button(say("run.fixes.take"), take));
}

/** Asks for the inputs of a skill. {} if it needs none, null if the person does not want to. */
function ask({ inputs, title, name }) {
  const fields = Object.entries(inputs).map(([key, about]) => [key, about, field({ type: steps.SECRET.test(key) ? "password" : "text" })]);
  if (!fields.length) return {};
  const go = (close) => () => {
    const open = fields.find(([, , box]) => !box.value.trim());
    if (open) open[2].focus();
    else close(Object.fromEntries(fields.map(([key, , box]) => [key, box.value])));
  };
  return sheet({
    title: title || name, content: group({}, fields.map(([key, about, box]) => row({ title: key, note: about, wide: true }, box))),
    buttons: (close) => [button(say("cancel"), () => close(null)), button(say("run"), go(close), { kind: "primary" })],
  });
}

// ---------- Editor ----------

function editor(skill, file, changed, show, save) {
  const keep = (next, at) => {
    kept.set(skill.name, next);
    show();
    if (at !== undefined) document.querySelectorAll(".edits .grip")[at]?.focus();
  };
  const list = el("ol.edits", { role: "list" }, changed.map((step, i) => {
    const { icon, colour, title, note } = steps.describe(step.line);
    const edit = async () => {
      const line = await wish(step.line);
      if (line) keep(changed.with(i, { ...step, line }));
    };
    return el("li.row", null,
      el("button.remove", { type: "button", "aria-label": say("step.remove", title), onclick: () => keep(changed.toSpliced(i, 1)) }, symbol("minus")),
      tile(icon, colour), el("button.words", { type: "button", onclick: edit }, el("span.title", null, pills(title)), note && el("span.note", null, note)),
      grip({ label: say("step.move", title), onmove: (from, to) => keep(changed.toSpliced(from, 1).toSpliced(to, 0, changed[from]), to) }));
  }));
  const more = async () => {
    const line = await wish("");
    if (line) keep([...changed, { above: [], line }]);
  };
  const cancel = () => {
    kept.delete(skill.name);
    show();
  };
  return [
    group({ title: say("steps", changed.length), note: [say("edit.note"), skill.bundled && el("span.line", null, say("skill.copy"))] }, changed.length > 0 && list, el("button.row", { type: "button", onclick: more }, el("span.add", null, symbol("plus")), el("span.words", null, el("span.title", null, say("step.add"))))),
    el("div.buttons", null, button(say("cancel"), cancel), button(say("save"), () => save(steps.close({ ...file, steps: changed })), { kind: "primary" })),
  ];
}

/** Asks what a step should do. Resolves to its line, or to null. */
function wish(line) {
  const [code, remark] = steps.cut(line), simple = !code || steps.simple(code);
  const old = simple && code ? steps.parse(code) : { name: simple ? "tap" : "other", maybe: false, way: "", what: [simple ? "" : code], options: "" };
  const now = { ...old, what: old.what[0] }, fields = el("div"), about = el("div");
  const text = (id, hint) => {
    const box = field({ value: now.what, hint });
    box.addEventListener("input", () => (now.what = box.value));
    return row({ id, wide: true }, box);
  };
  const way = (...ways) => {
    if (!ways.includes(now.way)) now.way = ways[0];
    return row({ title: say("step.way"), wide: true }, segmented({ value: now.way, options: ways.map((w) => [w, say(`way.${w}`)]), onchange: (w) => {
      if (now.name === "scroll" && (w === "to" || now.way === "to")) now.what = ""; // a text here, a number of screens there
      now.way = w;
      if (now.name === "scroll") show();
    } }));
  };
  const seen = () => text("step.what", say("step.what.hint"));
  const rows = {
    tap: () => [seen()], hold: () => [seen()], double: () => [seen()], expect: () => [seen()], gone: () => [seen()], open: () => [text("step.app", say("step.app.hint"))],
    type: () => [text("step.text", "")], paste: () => [text("step.text", "")], key: () => [text("step.key.which", "enter")], other: () => [text("step.other.line", "swipe 250 800 250 300")],
    set: () => [text("step.switch", say("step.switch.hint")), way("on", "off")], scroll: () => [way("down", "up", "to"), now.way === "to" && seen()],
    wait: () => {
      now.what = Math.min(60, Math.max(1, Math.round(Number(now.what) || 1)));
      return [row({ title: say("step.time") }, stepper({ value: now.what, min: 1, max: 60, words: (n) => say("step.seconds", n), onchange: (n) => (now.what = n) }))];
    },
  };
  const show = () => {
    const there = steps.MAYBE.includes(now.name) && row({ id: "step.maybe" }, toggle({ value: now.maybe, onchange: (on) => (now.maybe = on) }));
    fields.replaceChildren(group({}, ...(rows[now.name]?.() ?? []), there) ?? "");
  };
  const kinds = [...steps.KINDS, "other"].map((kind) => [kind, say(`kind.${kind}`)]);
  about.append(group({}, row({ title: say("step.kind") }, select({ value: now.name, options: kinds, onchange: (kind) => {
    if (kind === "other" && String(now.what).trim()) now.what = steps.compose({ ...now, what: [String(now.what)] });
    else if ([kind, now.name].some((k) => k === "other" || k === "wait")) now.what = "";
    now.name = kind;
    show();
  } }))), fields);
  show();
  const take = (close) => () => {
    const open = [...fields.querySelectorAll(".field")].find((box) => !box.value.trim());
    if (open || (now.name === "other" && /^[#`~]/.test(now.what.trim()))) return (open ?? fields.querySelector(".field")).focus(); // a remark is no step, and ``` would end them all
    if (now.name === "wait") now.what = fields.querySelector("[role=spinbutton]").ariaValueNow; // the stepper itself tells it only after a moment
    const what = String(now.what).trim(), same = now.name === old.name && what === old.what[0] && now.way === old.way;
    const rest = same ? remark : steps.lasting(remark);
    if (now.name === "other") return close(same ? line : what + (rest && `  # ${rest}`));
    return close(same && now.maybe === old.maybe ? line : steps.compose({ ...now, what: [what], options: same ? now.options : "" }, rest));
  };
  return sheet({ title: say(code ? "step.change" : "step.add"), content: about, buttons: (close) => [
    button(say("cancel"), () => close(null)), button(say("done"), take(close), { kind: "primary" }),
  ] });
}
