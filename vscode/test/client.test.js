// SPDX-License-Identifier: FSL-1.1-MIT
"use strict";

const assert = require("node:assert/strict");
const { mkdirSync, renameSync, rmSync, writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { after, before, test } = require("node:test");
const { home, start, until } = require("./help");
const { ApiError, call, events, forever, pictures } = require("../client");

const NOT_RUNNING = { name: "Error", code: "NOT_RUNNING" };
let phone;
before(async () => { phone = await start(); });
after(() => phone.stop());

test("a request brings an answer, or the reason why not", async () => {
  assert.equal((await call("GET", "status")).phone.name, "Test phone");
  assert.equal((await call("POST", "act", { body: { steps: "type Grüezi", who: "VS Code" } })).text, "type Grüezi");
  assert.deepEqual(phone.calls.at(-1), ["VS Code", "type Grüezi"]);
  await assert.rejects(call("POST", "act", { body: { steps: "tap Nowhere" } }), (error) => error instanceof ApiError && error.code === "NOT_FOUND" && error.detail === "Nowhere");
  await assert.rejects(call("GET", "nothing"), { code: "BAD_REQUEST" });
});

test("events begin with the state and bring every change", async () => {
  const end = new AbortController();
  const listen = events(end.signal);
  const { value: [kind, state] } = await listen.next();
  assert.deepEqual([kind, state.state], ["state", "ready"]);
  phone.set({ state: "ai", text: "reads «one\u2028two\n\ndata: three»" }); // characters that end a line for some, and not for others
  assert.equal((await listen.next()).value[1].text, "reads «one\u2028two\n\ndata: three»");
  phone.set({ state: "ready", text: "" });
  await listen.next();
  end.abort();
  assert.equal((await listen.next()).done, true);
});

test("the live picture comes as whole JPEG files", async () => {
  const end = new AbortController();
  const found = [];
  for await (const picture of pictures(300, 60, end.signal)) {
    found.push(picture);
    if (found.length === 5) break;
  }
  for (const picture of found) assert.deepEqual([picture.readUInt16BE(0), picture.readUInt16BE(picture.length - 2)], [0xffd8, 0xffd9]);
  assert.ok(new Set(found.map(String)).size > 1, "the same picture again and again");
});

test("ending the signal ends the work on the iPhone", async () => {
  const listening = new AbortController();
  const cancel = new AbortController();
  const listen = events(listening.signal);
  await listen.next();
  const run = call("POST", "skills/endless/run", { signal: cancel.signal });
  await until(() => phone.calls.some(([what, name]) => what === "skill" && name === "endless"));
  cancel.abort();
  await assert.rejects(run, { name: "AbortError" });
  assert.deepEqual((await listen.next()).value, ["notice", { title: "stopped", text: "endless" }]);
  listening.abort();
});

test("without MirrorHand every request says so", async (t) => {
  const [real, aside] = ["api.json", "aside.json"].map((name) => path.join(home, name));
  renameSync(real, aside);
  t.after(() => renameSync(aside, real));
  await assert.rejects(call("GET", "status"), NOT_RUNNING);

  // After a crash the file is still there: the port is free, or another program has taken it.
  const other = http.createServer((_, response) => response.writeHead(404, { "Content-Type": "text/html" }).end("<h1>Not Found</h1>"));
  await new Promise((resolve) => { other.listen(0, "127.0.0.1", resolve); });
  writeFileSync(real, JSON.stringify({ port: other.address().port, token: "old" }));
  await assert.rejects(call("GET", "status"), NOT_RUNNING);
  await new Promise((resolve) => { other.close(resolve); });
  await assert.rejects(call("GET", "status"), NOT_RUNNING);
  writeFileSync(real, '{"port": 8');
  await assert.rejects(call("GET", "status"), NOT_RUNNING);
});

test("api.json is in the home folder unless MIRRORHAND_HOME says otherwise", async (t) => {
  const { MIRRORHAND_HOME, USERPROFILE, HOME } = process.env;
  t.after(() => Object.assign(process.env, { MIRRORHAND_HOME, USERPROFILE, HOME }));
  const folder = path.join(home, "somebody");
  mkdirSync(path.join(folder, ".mirrorhand"), { recursive: true });
  t.after(() => rmSync(folder, { recursive: true }));
  delete process.env.MIRRORHAND_HOME;
  Object.assign(process.env, { USERPROFILE: folder, HOME: folder });
  await assert.rejects(call("GET", "status"), NOT_RUNNING);
  writeFileSync(path.join(folder, ".mirrorhand", "api.json"), require("node:fs").readFileSync(path.join(home, "api.json")));
  assert.equal((await call("GET", "status")).ok, true);
});

test("listening goes on after a break and ends with the signal", async (t) => {
  const report = t.mock.method(console, "error", () => {});
  const end = new AbortController();
  let times = 0;
  await forever(async () => {
    times += 1;
    if (times === 2) throw new ApiError("NOT_RUNNING");
    if (times === 3) throw new TypeError("our own mistake");
    if (times === 4) end.abort();
  }, end.signal, 1);
  assert.equal(times, 4);
  assert.deepEqual(report.mock.calls.map(({ arguments: [error] }) => error.message), ["our own mistake"]);
});
