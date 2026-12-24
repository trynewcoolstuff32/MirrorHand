// SPDX-License-Identifier: FSL-1.1-MIT
"use strict";

const assert = require("node:assert/strict");
const http = require("node:http");
const { test } = require("node:test");
const { find, guess } = require("../devserver");

const HTML = { "Content-Type": "text/html; charset=utf-8" };

/** Starts a server for one test and returns its port. */
async function serve(t, answer) {
  const server = http.createServer(answer);
  await new Promise((resolve) => { server.listen(0, "localhost", resolve); });
  t.after(() => server.closeAllConnections() ?? server.close());
  return server.address().port;
}

const project = (...ports) => [{ scripts: { dev: ports.map((port) => `tool --port ${port}`).join(" & ") } }];

test("the project says where to look", () => {
  assert.deepEqual(guess([{ scripts: { dev: "vite --port 4000", start: "PORT=4001 node . && next -p 4002", build: "tsc" } }], []),
    ["http://localhost:4000/", "http://localhost:4001/", "http://localhost:4002/"]);
  assert.deepEqual(guess([{ devDependencies: { vite: "^7", next: "16", typescript: "6" } }, { dependencies: { next: "16" } }], []),
    [5173, 5174, 5175, 3000, 3001, 3002].map((port) => `http://localhost:${port}/`));
  assert.deepEqual(guess([], ["http://localhost:9000/app", undefined, "http://[::1]:9001"]), ["http://localhost:9000/app", "http://[::1]:9001"]);
});

test("nothing but this PC is ever asked, whatever stands in the project", () => {
  assert.deepEqual(guess([], ["https://example.com/", "http://localhost.example.com/", "http://localhost@example.com/", "file:///C:/", "${command:x}"]), []);
  assert.deepEqual(guess([{ scripts: { dev: "a --port 0 --port 99999 --port x" }, dependencies: { constructor: "1", toString: "1" } }], []), []);
  assert.deepEqual(guess([{}, { scripts: null }, { scripts: "x", dependencies: "y" }, { scripts: { a: 1 } }], []), []);
});

test("websites are found with their titles, other servers are not", async (t) => {
  const shop = await serve(t, (_, response) => response.writeHead(200, HTML).end("<html><head><title>\n Shop </title></head></html>"));
  const slow = await serve(t, (_, response) => setTimeout(() => response.writeHead(200, HTML).end("<p>no title</p>"), 1200));
  const login = await serve(t, (_, response) => response.writeHead(302, { Location: "https://login.example/" }).end());
  const data = await serve(t, (_, response) => response.writeHead(200, { "Content-Type": "application/json" }).end("{}"));
  const missing = await serve(t, (_, response) => response.writeHead(404, HTML).end("<title>Not Found</title>"));
  const broken = await serve(t, (request) => request.socket.destroy());
  assert.deepEqual(await find(project(data, shop, missing, slow, broken, login), []), [
    { url: `http://localhost:${shop}/`, title: "Shop" },
    { url: `http://localhost:${slow}/`, title: "" },
    { url: `http://localhost:${login}/`, title: "" },
  ]);
});

test("without a hint from the project, the usual ports are asked", async (t) => {
  // Not with real connections: on these ports may be whatever the human is working on.
  const asked = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    asked.push(url);
    if (url !== "http://localhost:8000/") throw new TypeError("fetch failed");
    return new Response("<title>Django</title>", { headers: HTML });
  });
  assert.deepEqual(await find(project(4999), []), [{ url: "http://localhost:8000/", title: "Django" }]);
  assert.equal(asked[0], "http://localhost:4999/");
  assert.ok(asked.includes("http://localhost:3000/"));
  fetch.mock.mockImplementation(async () => { throw new TypeError("fetch failed"); });
  assert.deepEqual(await find([], []), []);
});
