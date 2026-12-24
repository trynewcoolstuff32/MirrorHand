// SPDX-License-Identifier: FSL-1.1-MIT
/** Charts out of plain elements. docs/STUDIO.md shows how to use them. */

import { el } from "./dom.js";
import { say } from "./words.js";

const LINES = 2; // above the ground

/**
 * Columns for things that follow each other, such as steps, as a card.
 *
 * items: [{ name, values }]. series: [{ name, words }], one for each value; words(value) says it with its unit. The values of an
 * item rise: 66, 176 and 380 ms are three parts of one column. A value that is missing leaves its part out.
 * Above the columns stands the median of everything, or what the mouse, a finger or the arrow keys point at.
 */
export function chart({ id, title, note, items, series, ends }) {
  const shown = items.filter(({ values }) => values.some((v) => v != null));
  if (!shown.length) return null;
  const tops = shown.map(({ values }) => Math.max(...values.map((v) => v ?? 0))), top = scale(tops);
  const what = el("p.what"), figures = series.map(() => el("strong")), hue = (s) => `.part-${series.length > 1 ? s : 1}`;
  const columns = shown.map(({ values }, i) => el(`i${tops[i] > top ? ".cut" : ""}`, null, parts(values, Math.min(1, top / tops[i]) / top, hue)));
  const pick = el("input", { type: "range", min: 0, max: shown.length - 1, value: shown.length - 1, "aria-label": title });
  const said = ({ values }) => series.map(({ name, words }, s) => values[s] != null && `${name} ${words(values[s])}`.trim()).filter(Boolean).join(", ");

  const tell = ({ name, values }) => {
    what.textContent = name;
    series.forEach(({ words }, s) => (figures[s].textContent = values[s] == null ? "–" : words(values[s])));
  };
  const typical = { name: say("typical"), values: series.map((_, s) => median(shown.map(({ values }) => values[s]))) };
  const point = (at) => {
    columns.forEach((column, i) => column.classList.toggle("at", i === at));
    tell(shown[at] ?? typical);
    if (!(at in shown)) return;
    pick.value = at;
    pick.setAttribute("aria-valuetext", `${shown[at].name}: ${said(shown[at])}`);
  };
  const plot = el("div.plot", { style: { "--gap": shown.length > 100 ? "0px" : "2px" } },
    lines(top, series.at(-1).words), el("div.bars", null, columns), pick);
  const under = ({ clientX }) => {
    const { left, width } = pick.getBoundingClientRect();
    point(Math.min(shown.length - 1, Math.max(0, Math.floor((clientX - left) / width * shown.length))));
  };
  plot.addEventListener("pointermove", under);
  plot.addEventListener("pointerdown", under);
  plot.addEventListener("pointerleave", () => point(-1));
  plot.addEventListener("click", (e) => {
    pick.focus({ preventScroll: true }); // a finger leaves at once: what it has chosen stays until the focus goes elsewhere
    under(e);
  });
  pick.addEventListener("input", () => point(Number(pick.value)));
  pick.addEventListener("focus", () => pick.matches(":focus-visible") && point(Number(pick.value)));
  pick.addEventListener("blur", () => point(-1));
  point(shown.length - 1); // so that a screen reader has a value to say
  point(-1);

  return el("section.group", { "data-row": id }, el("figure.card.chart", null,
    el("figcaption", null, el("h2", null, title), what),
    el("div.figures", null, series.map(({ name }, s) => el("span", null, series.length > 1 && el(`i${hue(s)}`), figures[s], el("small", null, name)))),
    plot, el("div.ends", null, ends.map((words) => el("span", null, words)))), note && el("p.remark", null, note));
}

/** The highest value, but one outlier must not press all others flat: what sticks out further is cut off, and its column shows that. */
function scale(tops) {
  const sorted = [...tops].sort((a, b) => a - b), high = Math.min(sorted.at(-1), 2.5 * sorted[Math.floor(0.9 * (sorted.length - 1))]) || 1;
  const step = 10 ** Math.floor(Math.log10(high / LINES));
  return LINES * step * [1, 2, 2.5, 5, 10].find((n) => n * step * LINES >= high * 0.98);
}

function parts(values, unit, hue) {
  let below = 0;
  return values.map((value, s) => {
    if (value == null) return null;
    const height = Math.max(0, value - below);
    below += height;
    return el(`b${hue(s)}`, { style: { "--height": `${100 * height * unit}%` } });
  }).filter(Boolean).reverse();
}

const lines = (top, words) => el("div.lines", { "aria-hidden": "true" }, Array.from({ length: LINES + 1 }, (_, i) =>
  el("span", { style: { "--at": i / LINES } }, i > 0 && words(top * i / LINES))));

export function median(values) {
  const sorted = values.filter((v) => v != null).sort((a, b) => a - b), middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : sorted.length ? (sorted[middle - 1] + sorted[middle]) / 2 : null;
}
