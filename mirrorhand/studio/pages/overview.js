// SPDX-License-Identifier: FSL-1.1-MIT
/** What the iPhone shows, what an AI does with it, and the last sessions. */

import { button, group, tile } from "../controls.js";
import { el } from "../dom.js";
import { call, film, maybe, missing } from "../server.js";
import { symbol } from "../symbols.js";
import { actor, doing, say } from "../words.js";
import { connect, shape } from "./devices.js";
import { session } from "./usage.js";

const CALM = 700; // ms; a question may appear just when somebody clicks at this place

export default {
  id: "overview",
  icon: "overview",
  colour: "blue",
  find: ["recent"],

  async show({ body, signal, watch }) {
    const [devices, past] = await Promise.all([maybe("GET /v1/devices", signal), maybe("GET /v1/sessions", signal)]);
    const [display] = devices?.devices.find((d) => d.active)?.displays ?? [];
    const screen = el("div.screen"), about = el("div.about"), activity = el("div.activity"), sessions = el("div"), steps = connect();
    const phone = el("figure.iphone", { style: shape(display) }, screen);
    const list = (found) => found && sessions.replaceChildren(recent(found.sessions));
    list(past);
    body.append(el("div.columns", null, activity, el("div.stage", null, phone, about), el("div.rest", null, steps, sessions)));

    const show = (status, old) => {
      if (old && old.state === status.state && old.paused === status.paused && old.ask?.id === status.ask?.id) {
        if (status.state === "ai") tell(activity.firstChild, status); // only the words: the button must stay under the finger
      } else activity.replaceChildren(now(status));
    };
    let playing = null;
    const play = (on) => {
      if (Boolean(playing) === on) return;
      playing?.abort();
      playing = on ? new AbortController() : null;
      if (!on) return;
      const canvas = el("canvas", { role: "img", "aria-label": say("phone.picture") });
      screen.replaceChildren(canvas);
      film(canvas, AbortSignal.any([signal, playing.signal]));
    };

    watch(({ link, status }, before) => {
      play(link === "open" && Boolean(status.phone?.picture));
      if (link !== "open") return; // the last picture stays
      const { state, phone: iphone } = status, [width, height] = iphone?.size ?? [500, 1082];
      phone.style.setProperty("--ratio", width / height);
      if (!iphone?.picture) screen.replaceChildren(symbol("phone"));
      steps.hidden = state !== "offline";
      about.replaceChildren(el("strong", null, iphone?.name || say("phone")), el("span.state", { "data-state": state }, say(`state.${state}`)));
      const { ask } = status, aimed = screen.querySelector(".spot");
      if (aimed?.dataset.ask !== String(ask?.id)) {
        aimed?.remove();
        if (ask?.box) screen.append(spot(ask));
      }
      show(status, before.status);
      if (before.status?.state === "ai" && state !== "ai") maybe("GET /v1/sessions", signal).then(list, () => {});
    });
  },
};

/** What the AI wants to touch, on the picture. */
const spot = ({ id, box: [left, top, right, bottom] }) => el("span.spot", {
  "data-ask": id, style: { "--inset": [top, 1 - right, 1 - bottom, left].map((share) => `${100 * share}%`).join(" ") },
});

function tell(card, status) {
  card.querySelector("h2").textContent = actor(status.who);
  card.querySelector("p").textContent = doing(status);
}

/** What happens right now, with the buttons that belong to it. */
function now(status) {
  const { state, who, ask, paused } = status;
  if (state === "approval" && ask) return question(who, ask);
  const card = (sign, title, note, action) => el("section.now", null, sign, el("div", null, el("h2", null, title), el("p", null, note)), action);
  const pause = state !== "offline" && button(say("pause"), () => call("POST /v1/pause", {}), { icon: "pause" });
  if (state === "ai") {
    const box = card(el("span.tile.blue", null, el("span.wave", null, el("i"), el("i"), el("i"), el("i"))), "", "", pause);
    tell(box, status);
    return box;
  }
  if (paused) return card(tile("person", "purple"), say("in.control"), say("in.control.note"), button(say("resume"), () => call("POST /v1/resume", {}), { kind: "primary", icon: "play" }));
  return card(tile("spark"), say("quiet"), say("quiet.note"), pause);
}

/** What it wants to do, and two answers. Also for a page on which somebody waits for it. */
export function question(who, { id, text, yes, no }) {
  const since = performance.now();
  const answer = (value) => async () => performance.now() - since > CALM && call("POST /v1/answer", { id, yes: value });
  return el("section.now.asks", null, tile("alert", "orange"), el("div", null, el("h2", null, say("asks", actor(who))), el("p", null, text)),
    el("div.buttons", null, button(no || say("no"), answer(false)), button(yes || say("yes"), answer(true), { kind: "primary" })));
}

const recent = (sessions) => group({ title: say("recent"), id: "recent" },
  sessions.length ? sessions.slice(0, 5).map((s) => session(s, missing.has("history") ? "usage" : "history")) : el("p.row.dim", null, say("sessions.none.note")));
