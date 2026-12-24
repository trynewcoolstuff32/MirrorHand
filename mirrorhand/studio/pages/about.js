// SPDX-License-Identifier: FSL-1.1-MIT
/** Which MirrorHand this is, and whether there is a newer one. It asks only when somebody presses the button. */

import { button, group, progress, row, sheet } from "../controls.js";
import { el } from "../dom.js";
import { call } from "../server.js";
import { number, say } from "../words.js";

export default {
  id: "about",
  icon: "info",
  colour: "grey",
  find: ["update", "licence"],

  async show({ body, signal, watch }) {
    const version = el("p"), place = el("div.update", { role: "status" });
    const install = (fresh) => async () => {
      const bar = progress({ label: say("update.loads", fresh), value: 0 }), leave = new AbortController();
      let close;
      watch(({ status }) => (bar.value = status?.update ?? bar.value));
      sheet({ title: say("update.loads", fresh), note: say("update.loads.note"), content: bar, buttons: (done) => {
        close = done;
        return button(say("cancel"), done);
      } }).then(() => leave.abort());
      try {
        await call("POST /v1/update/install", {}, AbortSignal.any([signal, leave.signal]));
      } catch (error) {
        if (error.code !== "NOT_RUNNING") throw error; // it has ended for the update, and the window waits until it is back
      } finally {
        close();
      }
    };
    const look = async () => {
      const { version: fresh, size } = await call("POST /v1/update/check", {}, signal);
      const next = fresh && button(say("update.install"), install(fresh), { kind: "primary", large: true });
      place.replaceChildren(el("strong", null, fresh ? say("update.found", fresh) : say("update.none")));
      if (!fresh) return;
      place.append(el("p", null, say("update.size", number(size / 1e6))), next);
      search.hidden = note.hidden = true; // there is only one thing left to do
      next.focus();
    };
    const search = button(say("update"), look), note = el("p.remark", null, say("update.note"));
    watch(({ status }) => (version.textContent = say("version", status.version)));
    body.append(
      el("section.hero", { "data-row": "update" }, el("img", { src: "icon.svg", alt: "", width: 80, height: 80 }), el("h2", null, "MirrorHand"), version, place, search, note),
      group({}, row({ id: "licence", value: "FSL-1.1-MIT" })));
  },
};
