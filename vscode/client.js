// SPDX-License-Identifier: FSL-1.1-MIT
/** The local API of MirrorHand (docs/API.md) for JavaScript. Knows nothing about VS Code. */
"use strict";

const { readFile } = require("node:fs/promises");
const http = require("node:http");
const { homedir } = require("node:os");
const path = require("node:path");
const { setTimeout: pause } = require("node:timers/promises");

/** code is for programs and never changes, detail explains it. */
class ApiError extends Error {
  constructor(code, detail = "") {
    super(`${code} ${detail}`.trim());
    this.code = code;
    this.detail = detail;
  }
}

/** Port and token. Both change when MirrorHand starts again, so they are read for every request. */
async function entry() {
  const home = process.env.MIRRORHAND_HOME || path.join(homedir(), ".mirrorhand");
  try {
    return JSON.parse(await readFile(path.join(home, "api.json"), "utf8"));
  } catch {
    throw new ApiError("NOT_RUNNING");
  }
}

/** Sends a request. Returns the answer as a stream, or throws what the API says about the mistake. */
async function send(method, route, { body, signal } = {}) {
  const { port, token } = await entry();
  const data = body ? JSON.stringify(body) : "";
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) };
  const response = await new Promise((resolve, reject) => {
    const request = http.request({ host: "127.0.0.1", port, path: `/v1/${route}`, method, headers, signal, agent: false }, resolve);
    request.on("error", (error) => reject(error.code === "ECONNREFUSED" ? new ApiError("NOT_RUNNING") : error));
    request.end(data);
  });
  if (response.statusCode !== 200) {
    const { code, detail } = await json(response).catch(() => ({ code: "NOT_RUNNING" })); // after a crash, another program may have the port
    throw new ApiError(code, detail);
  }
  return response;
}

async function json(response) {
  return JSON.parse(Buffer.concat(await response.toArray()).toString("utf8"));
}

/** A request with one answer. Ending the signal also ends the work on the iPhone. */
async function call(method, route, options) {
  return json(await send(method, route, options));
}

/** What happens, as [kind, data]. The first one is always the current state. */
async function* events(signal) {
  const response = await send("GET", "events", { signal });
  let text = "";
  for await (const piece of response.setEncoding("utf8")) {
    const blocks = (text + piece).split("\n\n");
    text = blocks.pop();
    for (const block of blocks) {
      const fields = Object.fromEntries(block.split("\n").map((line) => line.split(/: ?(.*)/s))); // s: JSON may hold U+2028
      if (fields.data) yield [fields.event, JSON.parse(fields.data)];
    }
  }
}

/** The live picture as one JPEG after the other. Nothing comes while the picture stays the same. */
async function* pictures(width, fps, signal) {
  let data = Buffer.alloc(0);
  for await (const piece of await send("GET", `stream?width=${width}&fps=${fps}`, { signal })) {
    data = Buffer.concat([data, piece]);
    for (let start; (start = data.indexOf("\r\n\r\n") + 4) > 3; ) {
      const end = start + Number(/Content-Length: (\d+)/.exec(data.toString("latin1", 0, start))[1]);
      if (data.length < end) break;
      yield data.subarray(start, end);
      data = data.subarray(end);
    }
  }
}

/** Listens again and again until the signal ends: MirrorHand may start later, or once more. */
async function forever(listen, signal, wait = 2000) {
  while (!signal.aborted) {
    await listen().catch((error) => error.code || console.error(error)); // without a code it is a mistake in our own program
    await pause(wait, undefined, { signal }).catch(() => {});
  }
}

module.exports = { ApiError, call, events, forever, pictures };
