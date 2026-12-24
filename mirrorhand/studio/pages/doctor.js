// SPDX-License-Identifier: FSL-1.1-MIT
/** Why the iPhone cannot be seen or used, and what helps. The checks build on each other, so there is one thing to do at a time. */

import { button, fold, group, hero, progress, row, toast } from "../controls.js";
import { add, el } from "../dom.js";
import { call } from "../server.js";
import { say } from "../words.js";

const SIGNS = { ok: ["check", "green"], warning: ["alert", "orange"], problem: ["alert", "red"], skipped: ["minus", "grey"] };

export default {
  id: "doctor",
  icon: "pulse",
  colour: "red",
  find: ["doctor.fix", "trial", "doctor.checks"],

  async show({ body, signal, watch }) {
    const place = el("div");
    let busy = false;
    const show = ({ checks }) => {
      const open = place.querySelector("details")?.open;
      place.replaceChildren(...report(checks, { check, fix, open, trial }));
    };
    const alone = async (work) => {
      if (busy) return null;
      busy = true;
      try {
        return await work();
      } finally {
        busy = false;
      }
    };
    /** Shows the new report. The title takes the focus, because the button that was pressed is gone. */
    const work = (line, sign) => alone(async () => {
      if (sign) place.querySelector(".hero").append(sign);
      try {
        const answer = await call(line, line.startsWith("POST") ? {} : null, signal), inside = place.contains(document.activeElement);
        show(answer);
        if (inside) place.querySelector("h2").focus();
        return answer;
      } finally {
        sign?.remove();
      }
    });
    const check = () => work("GET /v1/doctor");
    const fix = (id) => async () => {
      const answer = await work(`POST /v1/doctor/${encodeURIComponent(id)}/fix`, el("div.works", null, progress({ label: say("doctor.works") }), el("p", null, say("doctor.works"))));
      if (!answer) return;
      const fixed = answer.checks.filter((c) => answer.fixed.includes(c.id)).map((c) => c.title);
      if (fixed.length) toast(say("doctor.fixed", fixed.join(", ")));
      if (answer.failed) toast(say("doctor.failed"), { icon: "alert", bad: true, detail: answer.failed });
    };
    const test = () => alone(async () => {
      const { checks } = await call("POST /v1/doctor/try", {}, signal), card = trial.firstElementChild, bad = checks.some((c) => c.state === "problem");
      while (card.children.length > 1) card.lastElementChild.remove(); // the result of the last test
      add(card, checks.map((c) => (c.todo.length ? trouble(c) : line(c))));
      toast(say(bad ? "trial.bad" : "trial.ok"), bad ? { icon: "alert", bad } : {});
    });
    const trial = group({}, row({ id: "trial", icon: "phone", colour: "dark" }, button(say("trial.start"), test, { label: say("trial") })));
    show(await call("GET /v1/doctor", null, signal));
    body.append(place);
    const works = (status) => status && status.state !== "offline" && status.bluetooth;
    watch(({ status }, before) => {
      if (before.status && works(status) !== works(before.status)) check().catch(() => {}); // the person has just put it right, or it broke
    });
  },
};

function report(checks, { check, fix, open, trial }) {
  const bad = checks.find((c) => c.state === "problem"), hints = checks.filter((c) => c.state === "warning"), again = button(say("doctor.again"), check);
  const good = checks.filter((c) => c.state === "ok" || c.state === "warning").length;
  const top = bad ? hero({ icon: "alert", colour: "red", title: bad.detail, note: only(bad.todo), id: "doctor.fix" }, steps(bad.todo),
    el("div.buttons", null, bad.fix && button(say("doctor.fix"), fix("all"), { kind: "primary", large: true }), again))
    : hero({ icon: "check", colour: "green", title: say("doctor.ok"), note: say("doctor.ok.note"), id: "doctor.fix" }, again);
  return [
    top,
    group({ title: say("doctor.hints") }, hints.map((c) => trouble(c, c.fix && button(c.fix, fix(c.id))))),
    !bad && trial,
    fold({ title: say("doctor.checks"), value: say("doctor.count", good, checks.length), id: "doctor.checks", open }, checks.map(line)),
  ].filter(Boolean);
}

const sign = ({ state }) => ({ icon: SIGNS[state][0], colour: SIGNS[state][1] });
const line = (c) => row({ title: c.title, note: c.detail, ...sign(c) });

/** What is wrong, and what helps. */
const trouble = (c, ...controls) => add(row({ title: c.detail, note: only(c.todo), ...sign(c) }, ...controls), steps(c.todo));

/** What the person does: one thing alone needs no number, several come one after the other. */
const only = (todo) => (todo.length === 1 ? todo[0] : null);
const steps = (todo) => (todo.length > 1 ? el("ol.steps", null, todo.map((words) => el("li", null, words))) : null);
