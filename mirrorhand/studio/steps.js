// SPDX-License-Identifier: FSL-1.1-MIT
/**
 * The steps of a skill for people: the file apart and together again, and what each line says. docs/SKILLS.md describes the file.
 *
 * Nothing here decides whether a step can run. MirrorHand does that when the file is saved, so a line that this page does not
 * understand stays as it is.
 */

import { known, LOCALE, say } from "./words.js";

const OPTIONS = { tap: "nth", hold: "nth|s", double: "nth", set: "nth", scroll: "nth", pinch: "nth", swipe: "ms", expect: "t", gone: "t" };
const OTHER = { tapt: "tap", text: "type", sleep: "wait" }; // other names of the same step
const TEXT = /^"((?:[^"\\]|\\.)*)"$/, POINT = /^-?\d+(\.\d+)?\s+-?\d+(\.\d+)?$/; // «90 420», in units of the screen

/** The steps that the editor has fields for. */
export const KINDS = ["tap", "open", "type", "set", "scroll", "expect", "gone", "wait", "key", "home", "back", "apps", "hold", "double", "clear", "paste"];

/** Steps that can be left out if their target is not there. */
export const MAYBE = ["tap", "hold", "double", "set"];

/** Whether the editor has fields for everything that this line says. */
export function simple(code) {
  const steps = apart(code).map(parse), [{ name, what }] = steps;
  return steps.length === 1 && KINDS.includes(name) && what.length === 1 && !(MAYBE.includes(name) && POINT.test(what[0]));
}

const LOOKS = {
  open: ["overview", "blue"], home: ["home", "dark"], back: ["back", "dark"], apps: ["stack", "dark"], tap: ["tap", "blue"], hold: ["tap", "blue"],
  double: ["tap", "blue"], type: ["text", "purple"], paste: ["copy", "purple"], clear: ["text", "purple"], key: ["keyboard", "purple"], set: ["switch", "green"],
  scroll: ["updown", "teal"], flick: ["move", "teal"], swipe: ["move", "teal"], drag: ["move", "teal"], pinch: ["search", "teal"], expect: ["clock", "orange"],
  gone: ["clock", "orange"], wait: ["clock", "orange"], look: ["eye", "pink"], read: ["eye", "pink"], find: ["eye", "pink"], skill: ["flow", "indigo"],
};

/** Names of inputs that nobody should read over the shoulder, and that MirrorHand writes into no file. */
export const SECRET = /pass(word|wort|code)|kennwort|^(code|pin)[-_\d]*$/i;

const unquoted = (text) => (TEXT.test(text) ? TEXT.exec(text)[1].replace(/\\(.)/g, "$1") : text);
const quoted = (text) => `"${text.replace(/[\\"]/g, "\\$&")}"`;

// ---------- The file ----------

/**
 * { before, steps, after }: the lines above the steps, the steps as { above, line }, where «above» are the remarks on lines of their
 * own, and the lines from the last step on. null if the file has no steps that MirrorHand would run.
 */
export function open(text) {
  const lines = text.split(/\r?\n/);
  let fence = "", from = -1, to = -1;
  lines.forEach((line, i) => {
    const mark = /^ {0,3}(`{3,}|~{3,})\s*(.*)/.exec(line);
    if (!mark || to >= 0) return;
    if (!fence) {
      fence = mark[1];
      if (/^act(\s|$)/.test(mark[2])) from = i + 1;
    } else if (mark[1].startsWith(fence) && !mark[2]) {
      fence = "";
      if (from >= 0) to = i;
    }
  });
  if (to < 0) return null;
  const steps = [];
  let above = [];
  for (const line of lines.slice(from, to)) {
    if (cut(line)[0]) {
      steps.push({ above, line });
      above = [];
    } else above.push(line);
  }
  return { before: lines.slice(0, from), steps, after: [...above, ...lines.slice(to)] };
}

export const close = ({ before, steps, after }) => [...before, ...steps.flatMap(({ above, line }) => [...above, line]), ...after].join("\n");

/** Step and remark. A # inside of quotes or in front of a word, as in «tap #1», belongs to the step. */
export function cut(line) {
  if (/^\s*#/.test(line)) return ["", line.trim().slice(1).trim()];
  for (const { 0: piece, index } of line.matchAll(/"(?:[^"\\]|\\.)*"|\S+/g)) {
    if (piece.normalize("NFKC").replace(/[\p{Cf}\p{Mn}\p{Me}]/gu, "") === "#") return [line.slice(0, index).trim(), line.slice(index + piece.length).trim()];
  }
  return [line.trim(), ""];
}

/** «tap A; tap B» at each «;» outside of quotes. */
const apart = (code) => (code.match(/(?:(?<!\S)"(?:[^"\\]|\\.)*"|\\.|[^;])+/g) ?? []).map((step) => step.trim()).filter(Boolean);

/** How many steps MirrorHand counts in these lines, or NaN if one of them runs another skill with steps of its own. */
export const count = (steps) => steps.reduce((sum, { line }) => sum + apart(cut(line)[0]).reduce((n, step) => (step.startsWith("skill ") ? NaN : n + 1), 0), 0);

// ---------- One step ----------

/** { name, maybe, way, what, options } of a step. way: the word that says which way, such as «on» or «down». what: its texts. */
export function parse(code) {
  const [word] = code.split(/\s/, 1), said = word.replace(/\?$/, ""), name = OTHER[said] ?? said, step = { name, maybe: word !== said, way: "", options: "" };
  let rest = code.slice(word.length).trim();
  const options = OPTIONS[name] && new RegExp(`(?:(?:^|\\s+)(?:${OPTIONS[name]})=\\S+)+$`).exec(rest);
  if (options) [step.options, rest] = [options[0].trim(), rest.slice(0, options.index).trim()];
  const way = name === "set" ? /^(?<what>.*?)\s*\b(?<way>on|off)$/ : name === "scroll" || name === "pinch" ? /^(?<way>\w+)\s*(?<what>.*)$/ : null;
  const found = way?.exec(rest)?.groups ?? (name === "flick" || name === "rotate" ? { way: rest, what: "" } : { way: "", what: rest });
  const texts = name === "expect" || name === "gone" ? found.what.match(/"(?:[^"\\]|\\.)*"/g) : name === "drag" ? found.what.split(" to ") : null;
  const several = texts?.length > 1 && (name === "drag" || texts.join("").length === found.what.replace(/\s+(?=")/g, "").length);
  return { ...step, way: found.way, what: several ? texts.map(unquoted) : [unquoted(found.what)] };
}

/** The line for these values, with what remains true of its old remark. */
export function compose({ name, maybe, way, what: [what = ""], options }, remark = "") {
  const text = ["home", "back", "apps", "clear"].includes(name) ? "" : name === "wait" || name === "key" || name === "scroll" && way !== "to" ? what : what && quoted(what);
  const ways = name === "set" ? [text, way] : name === "scroll" ? [way, text] : [text];
  const words = [name + (maybe && MAYBE.includes(name) ? "?" : ""), ...ways, options].filter(Boolean);
  return words.join(" ") + (remark && `  # ${remark}`);
}

const PLACE = /\b(was|(empty )?field) at [\d.]+,\s?[\d.]+|\bbeside "(?:[^"\\]|\\.)*"( at [\d.]+,\s?[\d.]+)?|\blooks like icon-[\w-]+\.png/g;

/** Of the remarks behind a step, those that are still true with another target: all but where the old one was. */
export const lasting = (remark) => apart(remark).map((part) => part.replace(PLACE, "").trim()).filter(Boolean).join("; ");

/** { icon, colour, title, note } of a line, in words for people. */
export function describe(line) {
  const steps = apart(cut(line)[0]).map(parse), [first] = steps;
  const [icon, colour] = LOOKS[first.name] ?? ["code", "grey"];
  const title = steps.map(sentence).join(" · ");
  return { icon, colour, title: title[0].toUpperCase() + title.slice(1), note: steps.some((s) => s.maybe) && say("step.maybe") };
}

const either = new Intl.ListFormat(LOCALE, { type: "disjunction" });

function sentence({ name, way, what }) {
  const key = `step.${name}${way && `.${way}`}`;
  if (!known(key)) return [name, way, ...what].filter(Boolean).join(" ");
  const named = (text) => (POINT.test(text) ? say("step.place") : /^\{[^{}]+\}$/.test(text) ? text : say("step.quoted", text)); // an input is no text
  if (name === "expect" || name === "gone") return say(key, either.format(what.map(named)));
  if (name === "wait" || name === "key" || name === "pick") return say(key, what[0]);
  if (name === "close" && !what[0]) return say("step.close.front");
  return say(key, ...(name === "skill" ? [what[0].split(" ")[0]] : what).map(named));
}
