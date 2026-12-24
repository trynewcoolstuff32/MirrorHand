// SPDX-License-Identifier: FSL-1.1-MIT
/** What an AI may do, what it gets to see, and what stays on this PC. Which kinds there are, MirrorHand says. */

import { group, row, select, toggle } from "../controls.js";
import { add } from "../dom.js";
import { call } from "../server.js";
import { known, say } from "../words.js";

const MAY = {
  send: ["send", "blue"], pay: ["bag", "green"], delete: ["bin", "red"], post: ["share", "orange"], call: ["call", "teal"], account: ["person", "indigo"],
  logout: ["door", "grey"], reset: ["refresh", "dark"], connection: ["phone", "pink"],
};
const HIDE = {
  phone: ["call", "green"], mail: ["mail", "blue"], card: ["card", "orange"], iban: ["bank", "indigo"], id: ["person", "teal"], code: ["code", "purple"],
  notice: ["bell", "red"],
};

const change = (settings) => call("PUT /v1/settings", settings);

export default {
  id: "approvals",
  icon: "shield",
  colour: "blue",
  find: [...Object.keys(MAY).map((kind) => `may.${kind}`), ...Object.keys(HIDE).map((kind) => `hide.${kind}`), "journal", "journal.typed", "notices"],

  async show({ body, signal }) {
    const { approvals, masking, journal, notices } = await call("GET /v1/settings", null, signal);
    const options = ["ask", "allow", "never"].map((answer) => [answer, say(`may.${answer}`)]);
    const may = (kind, value) => select({ value, options, onchange: (answer) => change({ approvals: { [kind]: answer } }) });
    const hide = (kind, value) => toggle({ value, onchange: (on) => change({ masking: { [kind]: on } }) });
    add(body,
      group({ title: say("may"), note: say("may.note") }, kinds("may", MAY, approvals, may)),
      group({ title: say("hide"), note: say("hide.note") }, kinds("hide", HIDE, masking, hide)),
      group({ title: say("kept") }, journal && sessions(journal),
        notices !== undefined && row({ id: "notices" }, toggle({ value: notices, onchange: (on) => change({ notices: on }) }))));
  },
};

const kinds = (list, looks, values, control) => Object.entries(values ?? {}).map(([kind, value]) => {
  const id = `${list}.${kind}`, [icon, colour] = looks[kind] ?? ["info", "grey"];
  return row({ id, title: known(id) ? say(id) : kind, icon, colour }, control(kind, value));
});

function sessions({ on, typed }) {
  const texts = row({ id: "journal.typed" }, toggle({ value: typed, onchange: (value) => change({ journal: { typed: value } }) }));
  const record = async (value) => {
    await change({ journal: { on: value } });
    texts.hidden = !value;
  };
  texts.hidden = !on;
  return [row({ id: "journal" }, toggle({ value: on, onchange: record })), texts];
}
