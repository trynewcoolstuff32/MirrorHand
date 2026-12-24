// SPDX-License-Identifier: FSL-1.1-MIT
/** Inside the view: draws what the extension sends and reports what the mouse does. */
"use strict";

{
  const { postMessage } = globalThis.acquireVsCodeApi();
  const [question, status, phone] = ["section", "body > p", "canvas"].map((name) => document.querySelector(name));
  const [yes, no] = question.querySelectorAll("button");
  let ask;
  let start;
  let calm = 0;

  /** Something has moved under the mouse. For a moment, clicks do not count: they were meant for what was there before. */
  const moved = () => {
    start = undefined;
    calm = performance.now() + 700;
  };

  /** Where the mouse is, in units of a 500th of the width. Outside of the picture, the nearest point of its edge. */
  const place = (event) => {
    const box = phone.getBoundingClientRect();
    const inside = (value, size) => (Math.min(Math.max(value, 0), size) * 500) / box.width;
    return [inside(event.clientX - box.left, box.width), inside(event.clientY - box.top, box.height)];
  };

  phone.addEventListener("pointerdown", (event) => {
    if (event.button || event.timeStamp < calm) return;
    phone.setPointerCapture(event.pointerId);
    start = { from: place(event), time: event.timeStamp };
  });
  phone.addEventListener("pointerup", (event) => {
    if (start) postMessage({ movement: { from: start.from, to: place(event), ms: event.timeStamp - start.time } });
    start = undefined;
  });
  phone.addEventListener("pointercancel", () => { start = undefined; });
  for (const button of [yes, no]) {
    button.addEventListener("click", (event) => {
      if (event.timeStamp < calm) return;
      postMessage({ answer: { id: ask.id, yes: button === yes } });
      question.hidden = true;
      moved();
    });
  }

  const draw = async (jpeg) => {
    try {
      const picture = await createImageBitmap(new Blob([jpeg]));
      if (phone.width !== picture.width || phone.height !== picture.height) {
        [phone.width, phone.height] = [picture.width, picture.height];
        moved();
      }
      phone.getContext("2d").drawImage(picture, 0, 0);
    } finally {
      postMessage({ drawn: true });
    }
  };

  const write = (element, text) => { if (element.textContent !== text) element.textContent = text; }; // a screen reader reads out whatever is written

  const show = ({ hint, ask: next }) => {
    if (next?.id !== ask?.id || phone.hidden !== Boolean(hint)) moved();
    ask = next;
    write(status, hint);
    phone.hidden = Boolean(hint);
    question.hidden = !ask;
    if (ask) [question.firstChild, yes, no].forEach((element, i) => write(element, [ask.text, ask.yes, ask.no][i]));
  };

  window.addEventListener("message", ({ data }) => (data.picture ? draw(data.picture) : show(data)));
  postMessage({ loaded: true });
}
