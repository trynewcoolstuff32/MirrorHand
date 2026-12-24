// SPDX-License-Identifier: FSL-1.1-MIT
"use strict";

const assert = require("node:assert/strict");
const { mkdirSync, writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { after, before, beforeEach, test } = require("node:test");
const { home, pause, start, until } = require("./help");
const vscode = require("vscode");
const { activate } = require("../extension");
const { step } = require("../view");

const { human, seen, workspace } = vscode;
const memory = new Map();
const context = {
  extensionUri: new vscode.Uri(path.join(__dirname, "..")),
  subscriptions: [],
  workspaceState: { get: (key) => memory.get(key), update: async (key, value) => void memory.set(key, value) },
};
const run = (name) => seen.commands[`mirrorhand.${name}`]();
let phone;

before(async () => {
  activate(context); // before MirrorHand runs: people start them in any order
  await pause(500);
  assert.deepEqual([seen.bar.shown, seen.context], [false, {}]);
  phone = await start();
  await until(() => seen.bar.shown, "the state in the status bar");
});
after(async () => {
  await phone.stop();
  await until(() => !seen.bar.shown, "the end of MirrorHand");
  assert.deepEqual(seen.context, { "mirrorhand.running": false, "mirrorhand.paused": false });
  for (const item of context.subscriptions) item.dispose();
  assert.deepEqual(seen.commands, {});
});
beforeEach(() => {
  for (const list of [seen.messages, seen.questions, seen.documents, seen.titles, human.answers]) list.length = 0;
});

test("the status bar shows the state", async () => {
  const { bar } = seen;
  assert.deepEqual([bar.text, bar.tooltip, bar.backgroundColor], ["$(device-mobile) iPhone ready", "MirrorHand: iPhone ready", undefined]);
  assert.deepEqual(seen.context, { "mirrorhand.running": true, "mirrorhand.paused": false });

  phone.set({ state: "ai", who: "Claude", text: `types $(trash) ${"x".repeat(60)}` });
  await until(() => bar.text.includes("Claude"));
  assert.equal(bar.text, `$(loading~spin) Claude types $ (trash) ${"x".repeat(26)}…`);
  assert.ok(bar.tooltip.endsWith("x".repeat(60)));

  phone.set({ state: "approval", text: "", ask: { id: 7, text: "Send?", yes: "Send", no: "Don't send" } });
  await until(() => bar.backgroundColor);
  assert.deepEqual([bar.text, bar.backgroundColor.id], ["$(question) Claude has a question", "statusBarItem.warningBackground"]);

  phone.set({ state: "offline", who: "", ask: null });
  await until(() => bar.text === "$(debug-disconnect) iPhone not connected");
  phone.set({ state: "ready" });
  await until(() => bar.text === "$(device-mobile) iPhone ready");
});

test("pause and resume", async () => {
  await run("pause");
  await until(() => seen.context["mirrorhand.paused"]);
  assert.equal(seen.bar.text, "$(debug-pause) AI paused");
  await run("resume");
  await until(() => !seen.context["mirrorhand.paused"]);
});

test("a skill asks for its inputs and runs", async () => {
  human.answers.push((items) => items.find(({ label }) => label === "weather"), "Monday");
  await run("runSkill");
  assert.deepEqual(seen.questions.map(({ kind, title, prompt }) => [kind, title, prompt]), [["pick", undefined, undefined], ["input", "weather: day", "Which day"]]);
  assert.deepEqual(phone.calls.at(-1), ["skill", "weather", { day: "Monday" }]);
  assert.deepEqual([seen.titles, seen.messages], [["Skill weather is running"], [["information", "weather: Monday"]]]);
});

test("a skill does not run if the human gives up on a question", async () => {
  const before = phone.calls.length;
  human.answers.push(undefined);
  await run("runSkill");
  human.answers.push((items) => items[0], undefined);
  await run("runSkill");
  assert.deepEqual([phone.calls.length, seen.messages], [before, []]);
});

test("cancelling a skill ends it on the iPhone, without a message", async (t) => {
  human.cancel = true;
  t.after(() => { human.cancel = false; });
  human.answers.push((items) => items.find(({ label }) => label === "endless"), "");
  await run("runSkill");
  assert.deepEqual([phone.calls.at(-1)[1], seen.messages], ["endless", []]);
});

test("the website of the project is tested and the report opens", async (t) => {
  const server = http.createServer((_, response) => response.writeHead(200, { "Content-Type": "text/html" }).end("<title>Shop</title>"));
  await new Promise((resolve) => { server.listen(0, "localhost", resolve); });
  t.after(() => server.close());
  const url = `http://localhost:${server.address().port}/`;
  const folder = path.join(home, "project");
  mkdirSync(folder);
  writeFileSync(path.join(folder, "package.json"), JSON.stringify({ scripts: { dev: `vite --port ${server.address().port}` } }));
  writeFileSync(path.join(folder, "half.json"), '{"scripts": ');
  workspace.files = ["package.json", "half.json", "gone.json"].map((name) => path.join(folder, name));

  await run("testSite");
  assert.deepEqual([seen.questions, seen.messages], [[], []]);
  assert.deepEqual(phone.calls.at(-1), ["site", url, null]);
  assert.deepEqual(seen.documents, [{ language: "markdown", content: `# ${url}\n\nNothing found.\n` }]);
  assert.equal(seen.titles.at(-1), `Testing ${url} on the iPhone`);

  // Two of them: the human chooses. The second one comes from launch.json.
  workspace.launch = [{ url: `${url}admin` }, {}, null];
  human.answers.push((items) => items.find(({ label }) => label.endsWith("admin")));
  await run("testSite");
  assert.deepEqual(seen.questions[0].about.map(({ label, description }) => [label, description]), [[`${url}admin`, "Shop"], [url, "Shop"]].sort());
  assert.deepEqual(phone.calls.at(-1), ["site", `${url}admin`, null]);
});

test("a project that is not trusted has no say, and an address typed once is remembered", async (t) => {
  t.mock.method(globalThis, "fetch", async (url) => {
    assert.ok(!url.includes("9999"), "the project was asked");
    throw new TypeError("fetch failed"); // nobody there; the real usual ports belong to the human
  });
  Object.assign(workspace, { isTrusted: false, launch: [{ url: "http://localhost:9999/" }] });
  t.after(() => { workspace.isTrusted = true; });
  memory.clear();
  human.answers.push("http://localhost:7000/shop");
  await run("testSite");
  assert.deepEqual([seen.questions[0].kind, seen.questions[0].about], ["input", "http://localhost:3000/"]);
  assert.deepEqual(phone.calls.at(-1), ["site", "http://localhost:7000/shop", null]);

  human.answers.push(undefined);
  await run("testSite");
  assert.equal(seen.questions[1].about, "http://localhost:7000/shop");
  assert.ok(fetch.mock.calls.some(({ arguments: [url] }) => url === "http://localhost:7000/shop"));
  assert.equal(seen.documents.length, 1);
});

test("a bug report becomes a new document", async () => {
  human.answers.push("The button does nothing");
  await run("reportBug");
  assert.deepEqual(seen.documents, [{ language: "markdown", content: "# The button does nothing\n\n1. open Settings\n" }]);
  human.answers.push(undefined);
  await run("reportBug");
  assert.equal(seen.documents.length, 1);
});

test("mistakes are explained, and no text from outside becomes a link that runs a command", async () => {
  const view = open();
  view.events.emit("received", { movement: { from: [-1, 1], to: [-1, 1], ms: 5 } });
  await until(() => seen.messages.length);
  view.events.emit("dispose");
  assert.match(seen.messages[0][1], /^MirrorHand: BAD_STEP .*outside the screen/);
  human.answers.push((items) => ({ ...items[0], label: "broken" }), "[x](command:evil) $(trash)");
  await run("runSkill");
  assert.deepEqual(seen.messages.at(-1), ["warning", "broken: [x] (command:evil) $ (trash)"]);
  human.answers.push((items) => ({ ...items[0], inputs: { "[x](command:evil)": "[y](command:evil)" } }));
  await run("runSkill");
  assert.deepEqual([seen.questions.at(-1).title, seen.questions.at(-1).prompt], ["weather: [x] (command:evil)", "[y] (command:evil)"]);
});

/** Opens the view and lets its page load. */
function open() {
  const view = vscode.createView();
  view.posted = [];
  view.events.on("posted", (message) => {
    view.posted.push(message);
    if (message.picture) setImmediate(() => view.events.emit("received", { drawn: true }));
  });
  seen.provider.resolveWebviewView(view);
  view.events.emit("received", { loaded: true });
  return view;
}

test("the view shows the live picture, but only while it is visible", async () => {
  const view = open();
  const pictures = () => view.posted.filter(({ picture }) => picture).length;
  await until(() => pictures() > 3);
  assert.ok(view.posted.find(({ picture }) => picture).picture instanceof ArrayBuffer);
  assert.deepEqual(view.posted[0], { hint: "", ask: null });
  assert.equal(view.description, "iPhone ready");

  view.visible = false;
  view.events.emit("visibility");
  await pause(200);
  const before = pictures();
  await pause(300);
  assert.equal(pictures(), before);

  view.visible = true;
  view.events.emit("visibility");
  view.events.emit("received", { loaded: true }); // the page is new, and gets the last picture at once
  assert.equal(pictures(), before + 1);
  await until(() => pictures() > before + 3);
  view.events.emit("dispose");
  await pause(200);
  const end = pictures();
  await pause(300);
  assert.equal(pictures(), end);
});

test("the next picture waits until the page has drawn the last one", async () => {
  const view = vscode.createView();
  const posted = [];
  view.events.on("posted", (message) => message.picture && posted.push(message));
  seen.provider.resolveWebviewView(view);
  await pause(300);
  assert.equal(posted.length, 0); // still loading
  view.events.emit("received", { loaded: true });
  await until(() => posted.length === 1);
  await pause(300);
  assert.equal(posted.length, 1);
  view.events.emit("received", { drawn: true });
  await until(() => posted.length === 2);
  view.events.emit("dispose");
});

test("the question of an AI is shown and answered", async () => {
  const view = open();
  const ask = { id: 7, text: "Send?", yes: "Send", no: "Don't send" };
  phone.set({ state: "approval", who: "Claude", ask });
  await until(() => view.badge);
  assert.deepEqual([view.badge, view.posted.findLast(({ hint }) => hint === "").ask], [{ value: 1, tooltip: "Send?" }, ask]);
  view.events.emit("received", { answer: { id: 7, yes: false } });
  await until(() => !view.badge);
  assert.deepEqual(phone.calls.at(-1), ["answer", 7, false]);

  // If the answer does not arrive, the page gets the question once more.
  const before = view.posted.filter(({ hint }) => hint === "").length;
  view.events.emit("received", { answer: { id: 7 } });
  await until(() => seen.messages.length);
  assert.equal(view.posted.filter(({ hint }) => hint === "").length, before + 1);
  view.events.emit("dispose");
});

test("the view says what is missing", async () => {
  const view = open();
  const { provider } = seen;
  for (const phone of [{ picture: false }, null]) {
    provider.show({ phone }, "x");
    assert.match(view.posted.at(-1).hint, /Control Center/);
  }
  provider.show(undefined, undefined);
  assert.match(view.posted.at(-1).hint, /not running/);
  assert.equal(view.description, undefined);
  view.events.emit("dispose");
  provider.show(undefined, undefined); // without a view, nothing happens
});

test("movements of the mouse become steps, in their order", async () => {
  assert.equal(step({ from: [100.4, 200.6], to: [104, 203], ms: 80 }), "tap 100 201");
  assert.equal(step({ from: [100, 200], to: [100, 200], ms: 1234 }), "hold 100 200 s=1.2");
  assert.equal(step({ from: [100, 200], to: [100, 200], ms: 99_999 }), "hold 100 200 s=5.0");
  assert.equal(step({ from: [250, 900], to: [250, 300], ms: 180.7 }), "swipe 250 900 250 300 ms=181");
  assert.equal(step({ from: [0, 500], to: [400, 500], ms: 12 }), "swipe 0 500 400 500 ms=50");
  assert.equal(step({ from: [0, 500], to: [400, 500], ms: 60_000 }), "swipe 0 500 400 500 ms=3000");

  const view = open();
  const before = phone.calls.length;
  for (let x = 1; x < 9; x++) view.events.emit("received", { movement: { from: [x, 5], to: [x, 5], ms: 50 } });
  await until(() => phone.calls.length === before + 8);
  assert.deepEqual(phone.calls.slice(before), [1, 2, 3, 4, 5, 6, 7, 8].map((x) => ["VS Code", `tap ${x} 5`]));
  view.events.emit("dispose");
});
