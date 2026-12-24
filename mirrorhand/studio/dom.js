// SPDX-License-Identifier: FSL-1.1-MIT
/** Builds elements. Every text stays a text and never becomes markup: names, app contents and errors come from outside. */

/**
 * el("button.primary", { type: "button", onclick: save }, symbol("check"), "Save")
 *
 * An attribute that is false, null or undefined is left out, true stands alone. «style» takes custom properties, because
 * the content security policy allows no style attributes. Children that are null, true or false are left out: el("p", null, bad && text).
 */
export function el(kind, attributes, ...children) {
  const [tag, ...classes] = kind.split(".");
  const node = document.createElement(tag);
  if (classes.length) node.className = classes.join(" ");
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (value === false || value == null) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "style") for (const [property, v] of Object.entries(value)) node.style.setProperty(property, v);
    else node.setAttribute(name, value === true ? "" : value);
  }
  return add(node, ...children);
}

/** add(body, group(…), wanted && group(…)) puts children into an element that is there already, by the same rules. */
export function add(node, ...children) {
  node.append(...children.flat(Infinity).filter((c) => c != null && typeof c !== "boolean"));
  return node;
}

let last = 0;

/** An id for aria-labelledby and the like. */
export const fresh = (prefix) => `${prefix}-${++last}`;

export const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
