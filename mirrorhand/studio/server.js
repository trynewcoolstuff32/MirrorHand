// SPDX-License-Identifier: FSL-1.1-MIT
/**
 * The connection to MirrorHand: coming in, requests, and the state as it changes. docs/adr/0024-studio.md explains the way in.
 *
 * The page holds the secret path of its visit, the browser holds the cookie that belongs to it. Before the page uses them on a
 * new connection, whoever listens has to prove that it is MirrorHand: another program could have taken the port meanwhile.
 */

import { sleep } from "./dom.js";

const bytes = (text) => new TextEncoder().encode(text);
const hex = (buffer) => Array.from(new Uint8Array(buffer), (b) => b.toString(16).padStart(2, "0")).join("");
const listeners = new Set();
let visit = null; // { id, path }

/**
 * link: «new» until the first state is here, «open», «hidden» while nobody sees the window, «lost», or «out» if the studio has to be
 * opened again. status: what GET /v1/status says.
 */
export const live = { link: "new", status: null };

/** An error with a code from docs/API.md, or NOT_RUNNING. */
export class Failure extends Error {
  constructor(code, detail) {
    super(`${code} ${detail}`.trim());
    this.code = code;
    this.detail = detail;
  }
}

/** Calls the listener now and after every change, until the signal ends it. */
export function watch(listener, signal) {
  listeners.add(listener);
  signal?.addEventListener("abort", () => listeners.delete(listener));
  listener(live, {});
}

function tell(change) {
  const before = { ...live };
  Object.assign(live, change);
  for (const listener of [...listeners]) listener(live, before);
}

/** Where the page finds a path of the API, for an <iframe>. */
export const address = (path) => visit.path + path;

/** Ids of the pages for which this MirrorHand has no service, and of the settings that it leaves out. */
export const missing = new Set();

async function send(url, method, body, signal) {
  const more = body && { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } };
  let answer;
  try {
    answer = await (await fetch(url, { method, signal, ...more })).json();
  } catch (error) {
    throw signal?.aborted ? error : new Failure("NOT_RUNNING", "");
  }
  if (!answer.ok) throw new Failure(answer.code, answer.detail);
  return answer;
}

/** call("PUT /v1/settings", { sound: false }) returns the answer or throws a Failure. Ending the signal cancels long work. */
export function call(line, body, signal) {
  const [method, path] = line.split(" ");
  return send(address(path), method, body, signal);
}

/** The same, but null if this MirrorHand comes without that part. */
export async function maybe(line, signal) {
  try {
    return await call(line, null, signal);
  } catch (error) {
    if (error.code === "NOT_AVAILABLE") return null;
    throw error;
  }
}

/**
 * Draws the live picture on a canvas until the signal ends it. An <img> would need no code, but it is always one picture late:
 * browsers wait for the head of the next one, and that comes only when the screen changes again.
 */
export async function film(canvas, signal, width = 640, fps = 30) {
  const surface = canvas.getContext("bitmaprenderer"), head = new TextDecoder("latin1");
  let data = new Uint8Array(0);
  try {
    const { ok, body } = await fetch(address(`/v1/stream?width=${width}&fps=${fps}`), { signal });
    if (!ok) return;
    for await (const piece of body) {
      const more = new Uint8Array(data.length + piece.length);
      more.set(data);
      more.set(piece, data.length);
      data = more;
      for (let found; (found = /Content-Length: (\d+)\r\n\r\n/.exec(head.decode(data.subarray(0, 300)))); ) {
        const start = found.index + found[0].length, end = start + Number(found[1]);
        if (data.length < end) break;
        surface.transferFromImageBitmap(await createImageBitmap(new Blob([data.subarray(start, end)], { type: "image/jpeg" })));
        data = data.subarray(end);
      }
    }
  } catch (error) {
    if (!signal.aborted && !(error instanceof TypeError)) throw error; // a TypeError means that the connection is gone, and the shell says so
  }
}

/** Comes in with the key from the address, or goes on with the visit from before a reload. */
export async function begin() {
  const [place, key] = location.hash.split("?key=");
  if (key) {
    history.replaceState(null, "", place); // at once: it does not belong into the history
    visit = await send("enter", "POST", { key }).catch(() => null); // used already, or too old
  }
  visit ??= JSON.parse(sessionStorage.getItem("visit"));
  stay();
}

async function known() {
  const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
  const { proof } = await send("hello", "POST", { id: visit.id, nonce });
  const key = await crypto.subtle.importKey("raw", bytes(visit.path), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return proof === hex(await crypto.subtle.sign("HMAC", key, bytes(`${location.host} ${nonce}`)));
}

/** Keeps the connection while the window can be seen. A hidden one must not take one of the 6 connections that the browser allows. */
async function stay() {
  while (visit) {
    while (document.hidden) await new Promise((seen) => document.addEventListener("visibilitychange", seen, { once: true }));
    try {
      if (!(await known())) throw new Failure("UNAUTHORIZED", "");
      sessionStorage.setItem("visit", JSON.stringify({ id: visit.id, path: visit.path })); // survives F5, but only while MirrorHand answers
      if (await listen()) {
        tell({ link: "hidden" });
        continue;
      }
    } catch (error) {
      if (error.code === "UNAUTHORIZED") break;
      sessionStorage.removeItem("visit"); // the next page at this address could be somebody else's
    }
    tell({ link: "lost" }); // or the person is just leaving the page: then nothing of this is seen
    await sleep(1000);
  }
  tell({ link: "out" });
}

/** The state as it changes. Ends with true when the window is hidden, with false when the connection breaks. */
function listen() {
  return new Promise((done) => {
    const events = new EventSource(address("/v1/events"));
    const end = (hidden) => {
      events.close();
      document.removeEventListener("visibilitychange", hide);
      done(hidden);
    };
    const hide = () => document.hidden && end(true);
    events.addEventListener("state", ({ data }) => tell({ link: "open", status: JSON.parse(data) }));
    events.addEventListener("error", () => end(false));
    document.addEventListener("visibilitychange", hide);
  });
}
