// SPDX-License-Identifier: FSL-1.1-MIT
/** Language, picture and sound, keyboard, notifications, and when MirrorHand rests. Settings that this MirrorHand does not know are left out. */

import { group, row, segmented, select, shortcut, slider, stepper, tiles, toggle } from "../controls.js";
import { add, el } from "../dom.js";
import { call, Failure, maybe } from "../server.js";
import { symbol } from "../symbols.js";
import { duration, percent, say } from "../words.js";

const DIMMED = 30; // percent, when somebody turns it on
const EFFORTS = { claude: ["low", "medium", "high", "xhigh", "max"], codex: ["minimal", "low", "medium", "high", "xhigh"] };
const MODELS = { claude: [["fable", "Fable"], ["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"]], codex: [] }; // names that always mean the newest one
const SHORTCUTS = ["window", "home", "apps", "search", "lock", "quieter", "louder"];

const change = (name) => (value) => call("PUT /v1/settings", { [name]: value });

export default {
  id: "settings",
  icon: "settings",
  colour: "grey",
  find: ["language", "autostart", "auto_connect", "type_pin", "picture", "sound", "brightness", "layout", ...SHORTCUTS.map((name) => `shortcut.${name}`),
    "notify.phone", "notify.pc", "chat.ai", "chat.claude.model", "chat.claude.effort", "chat.codex.effort", "idle_pause"],

  async show({ body, signal }) {
    const [now, phones, talk] = await Promise.all([call("GET /v1/settings", null, signal), maybe("GET /v1/devices", signal), maybe("GET /v1/chat", signal)]);
    const setting = (name, control, look) => name in now && row({ id: name, ...look }, control({ value: now[name], onchange: change(name) }));
    add(body,
      group({ title: say("general") }, setting("language", language, { wide: true }), setting("autostart", toggle), setting("auto_connect", toggle),
        setting("type_pin", toggle)),
      group({ title: say("media") }, setting("picture", size, { wide: true }), setting("sound", toggle), "brightness" in now && brightness(now)),
      keys(phones),
      group({ title: say("shortcuts"), note: say("shortcuts.note") }, SHORTCUTS.filter((name) => name in (now.shortcuts ?? {})).map((name) =>
        row({ id: `shortcut.${name}` }, shortcut({ value: now.shortcuts[name], onchange: assign(name) })))),
      group({ title: say("notify"), note: say("notify.note") }, ["phone", "pc"].filter((place) => place in (now.notify ?? {})).map((place) =>
        row({ id: `notify.${place}` }, toggle({ value: now.notify[place], onchange: (on) => change("notify")({ [place]: on }) })))),
      now.chat && talk && chat(now.chat, talk.ai.map((name) => name.toLowerCase())),
      group({ title: say("rest") }, setting("idle_pause", rest)));
  },
};

const language = ({ value, onchange }) => segmented({
  value, options: [["auto", say("language.auto")], ["de", "Deutsch"], ["en", "English"]],
  onchange: (chosen) => onchange(chosen).then(() => location.reload()),
});

const size = (about) => tiles({
  ...about, options: [["fast", 1080], ["balanced", 1440], ["sharp", 1800]].map(([name, height]) => [height, say(`picture.${name}`), `${height} px`, symbol(`dots.${name}`)]),
});

const rest = (about) => stepper({ ...about, min: 0, max: 60, step: 5, words: (minutes) => (minutes ? duration(60 * minutes) : say("never")) });

/** Off means that MirrorHand leaves the brightness alone. */
function brightness({ brightness: value }) {
  const set = change("brightness"), words = (v) => percent(v / 100);
  const level = (v) => row({ title: say("brightness.level"), wide: true }, slider({ value: v, min: 0, max: 100, step: 5, words, onchange: set }));
  const place = el("div", { hidden: value === null }, level(value ?? DIMMED));
  const onchange = async (on) => {
    await set(on ? DIMMED : null);
    place.replaceChildren(level(DIMMED));
    place.hidden = !on;
  };
  return [row({ id: "brightness" }, toggle({ value: value !== null, onchange })), place];
}

/** The layout belongs to the iPhone: this one is for the iPhone in use, the others have theirs under «Devices». */
function keys(phones) {
  const phone = phones?.devices.find((d) => d.active);
  const onchange = (layout) => call(`PUT /v1/devices/${encodeURIComponent(phone.id)}`, { layout });
  return phone && group({ title: say("keyboard") }, row({ id: "layout" }, select({ value: phone.layout, options: phones.layouts.map((l) => [l.id, l.name]), onchange })));
}

/** Which program answers in the window with the iPhone, and how it thinks. Only for those on this PC. */
function chat(now, programs) {
  const pick = (ai, what, options) => {
    const more = now[ai][what] && !options.some(([v]) => v === now[ai][what]) ? [[now[ai][what], now[ai][what]]] : []; // set by another program
    const about = { value: now[ai][what], options: [["", say(`chat.same.${ai}`)], ...options, ...more], onchange: (value) => change("chat")({ [ai]: { [what]: value } }) };
    return about.options.length > 1 && row({ id: `chat.${ai}.${what}` }, select(about));
  };
  const answers = segmented({ value: now.ai, options: [["", say("language.auto")], ["claude", "Claude"], ["codex", "Codex"]], onchange: (ai) => change("chat")({ ai }) });
  return group({ title: say("chat"), note: programs.length > 0 && say("chat.note") },
    programs.length > 1 && row({ id: "chat.ai", wide: true }, answers),
    programs.map((ai) => [pick(ai, "model", MODELS[ai]), pick(ai, "effort", EFFORTS[ai].map((e) => [e, say(`effort.${e}`)]))]),
    !programs.length && row({ id: "chat.none", icon: "spark", colour: "purple", href: "#/clients" }));
}

const assign = (name) => async (keys) => {
  const { shortcuts } = await call("GET /v1/settings"); // other windows change them too
  const other = SHORTCUTS.find((n) => n !== name && keys && shortcuts[n] === keys);
  if (other) throw new Failure("shortcut.taken", say(`shortcut.${other}`));
  await call("PUT /v1/settings", { shortcuts: { [name]: keys } });
};
