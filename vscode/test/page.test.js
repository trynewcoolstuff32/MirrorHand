// SPDX-License-Identifier: FSL-1.1-MIT
/** The whole way: the invented iPhone, the real API, the view and its page in a real browser, and back with the mouse. */
"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { after, before, test } = require("node:test");
const { pause, start, until } = require("./help");
const { Browser, EDGE } = require("./browser");
const vscode = require("vscode");
const { PhoneView } = require("../view");

const THEME = { "font-size": "13px", "font-family": "Segoe WPC", foreground: "rgb(204, 204, 204)", "button-background": "rgb(0, 120, 212)", "button-foreground": "rgb(255, 255, 255)" };
const RUNNING = { state: "ready", phone: { picture: true } };
const CALM = 800; // ms: for a moment after something has moved, clicks do not count
const skip = EDGE ? false : "Microsoft Edge is not installed";
const browser = new Browser();
const complaints = [];
let phone;
let provider;
let server;
let view;

before(async () => {
  if (skip) return;
  phone = await start();
  await browser.start();
  provider = new PhoneView(new vscode.Uri(path.join(__dirname, "..")), (error) => complaints.push(error.message));

  // What VS Code does around the page
  const types = { ".css": "text/css", ".js": "text/javascript" };
  server = http.createServer((request, response) => {
    if (request.url === "/") return response.writeHead(200, { "Content-Type": "text/html" }).end(view.webview.html);
    const file = path.join(__dirname, "..", "media", path.basename(request.url));
    return response.writeHead(200, { "Content-Type": types[path.extname(file)] }).end(readFileSync(file));
  });
  await new Promise((resolve) => { server.listen(0, "127.0.0.1", resolve); });
  const origin = `http://127.0.0.1:${server.address().port}`;
  view = vscode.createView();
  Object.assign(view.webview, { cspSource: origin, asWebviewUri: (uri) => `${origin}/${path.basename(uri.fsPath)}` });
  view.events.on("posted", ({ picture, ...rest }) => {
    const message = picture ? `{ picture: Uint8Array.fromBase64("${Buffer.from(picture).toString("base64")}").buffer }` : JSON.stringify(rest);
    browser.evaluate(`window.postMessage(${message})`).catch((error) => complaints.push(error.message));
  });
  browser.on("Runtime.bindingCalled", ({ payload }) => view.events.emit("received", JSON.parse(payload)));
  browser.on("Runtime.exceptionThrown", ({ exceptionDetails }) => complaints.push(exceptionDetails.text));
  browser.on("Log.entryAdded", ({ entry }) => entry.level === "error" && complaints.push(entry.text)); // also what the Content-Security-Policy stops
  for (const part of ["Runtime", "Log", "Page"]) await browser.send(`${part}.enable`);
  await browser.send("Runtime.addBinding", { name: "toExtension" });
  const theme = Object.entries(THEME).map(([name, value]) => `document.documentElement.style.setProperty("--vscode-${name}", "${value}");`).join("");
  await browser.send("Page.addScriptToEvaluateOnNewDocument", { source: `
    globalThis.acquireVsCodeApi = () => Object.freeze({ postMessage: (message) => toExtension(JSON.stringify(message)) });
    addEventListener("DOMContentLoaded", () => { ${theme} });` });

  await size(300, 700);
  provider.resolveWebviewView(view);
  provider.show(RUNNING, "iPhone ready");
  await browser.send("Page.navigate", { url: `${origin}/` });
  await until(() => browser.evaluate("document.querySelector('canvas').width === 500"), "a picture on the page");
  await pause(CALM);
});
after(async () => {
  if (skip) return;
  view.events.emit("dispose");
  await browser.close();
  server.closeAllConnections(); // a browser opens more of them than it uses
  server.close();
  await phone.stop();
  assert.deepEqual(complaints, []);
});

const size = (width, height) => browser.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
const box = () => browser.evaluate("(({ x, y, width, height }) => [x, y, width, height])(document.querySelector('canvas').getBoundingClientRect())");
const visible = () => browser.evaluate("[...document.querySelectorAll('section, body > p, canvas')].filter((e) => e.checkVisibility()).map((e) => e.localName).join(' ')");
const lastCall = (text) => until(() => phone.calls.at(-1)?.join(" ") === text, `${text}, but ${phone.calls.at(-1)}`);

test("the live picture appears and changes", { skip }, async () => {
  assert.equal(await visible(), "canvas");
  const pixel = () => browser.evaluate("[...document.querySelector('canvas').getContext('2d').getImageData(250, 500, 1, 1).data].join()");
  const [, green, blue] = (await pixel()).split(",").map(Number);
  assert.ok(Math.abs(green - 90) < 4 && Math.abs(blue - 200) < 4, `${green} ${blue}`); // the colour of the invented iPhone
  const first = await pixel();
  await until(async () => (await pixel()) !== first, "a change of the picture");
});

test("the picture keeps its shape and fits into every view", { skip }, async () => {
  for (const [width, height] of [[300, 700], [170, 900], [900, 250], [1400, 1500]]) {
    await size(width, height);
    const [x, y, w, h] = await box();
    assert.ok(Math.abs(h / w - 1082 / 500) < 0.02, `${w} x ${h} in ${width} x ${height}`);
    assert.ok(x >= 7.9 && y >= 7.9 && x + w <= width - 7.9 && y + h <= height - 7.9, `${[x, y, w, h]} in ${width} x ${height}`);
    assert.ok(w > width - 18 || h > height - 18 || w >= 500, `${w} x ${h} wastes room in ${width} x ${height}`);
  }
  await size(300, 700);
});

test("the mouse on the picture is a finger on the iPhone", { skip }, async () => {
  const [x, y, width, height] = await box();
  const at = (a, b) => [x + (a * width) / 500, y + (b * width) / 500];
  await browser.mouse([at(100, 200)]);
  await lastCall("VS Code tap 100 200");
  await browser.mouse([at(100, 200)], { ms: 700 });
  await until(() => Number(/^hold 100 200 s=(\d\.\d)$/.exec(phone.calls.at(-1)[1])?.[1]) >= 0.7, "a long press");
  await browser.mouse([at(250, 900), at(250, 600), at(250, 300)]);
  await until(() => /^swipe 250 900 250 300 ms=\d+$/.test(phone.calls.at(-1)[1]), "a swipe");
  await browser.mouse([at(400, 500), [x + width + 40, y - 30]]); // let go outside of the picture
  await until(() => /^swipe 400 500 500 0 ms=\d+$/.test(phone.calls.at(-1)[1]), "a swipe to the edge");

  const before = phone.calls.length;
  await browser.mouse([at(100, 200)], { button: "right" });
  await browser.mouse([[x + width / 2, y + height + 5]]); // beside the picture
  await pause(300);
  assert.equal(phone.calls.length, before);
});

test("a click does not hit what has just moved under the mouse", { skip }, async () => {
  const before = phone.calls.length;
  view.visible = false; // no live picture for a moment
  view.events.emit("visibility");
  const turn = (width, height) => browser.evaluate(`new OffscreenCanvas(${width}, ${height}).getContext("2d").canvas.convertToBlob({ type: "image/jpeg" })
    .then((picture) => picture.arrayBuffer()).then((picture) => window.postMessage({ picture }))`);

  // The iPhone is turned while the button is down.
  const [x, y] = await box();
  await browser.send("Input.dispatchMouseEvent", { type: "mousePressed", x: x + 100, y: y + 60, button: "left", clickCount: 1 });
  await turn(500, 231);
  await until(async () => (await box())[3] < 200, "a picture across");
  await browser.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: x + 100, y: y + 60, button: "left", clickCount: 1 });
  await browser.mouse([[150, 350]]);
  await pause(CALM);
  assert.equal(phone.calls.length, before);
  await browser.mouse([[150, 350]]);
  await until(() => phone.calls.length === before + 1);
  assert.match(phone.calls.at(-1).join(" "), /^VS Code tap 250 11[56]$/); // the middle of the picture

  await turn(500, 1082);
  view.visible = true;
  view.events.emit("visibility");
  await until(async () => (await box())[3] > 500, "the picture upright");
  await pause(CALM);
});

test("the question of an AI is text and nothing else, and gets one answer", { skip }, async () => {
  const ask = { id: 7, text: "<img src=x onerror=alert(1)> Send?", yes: "Send", no: "<b>Don't</b>" };
  provider.show({ ...RUNNING, ask }, "");
  await until(async () => (await visible()) === "section canvas", "the question");
  assert.deepEqual(await browser.evaluate("[...document.querySelectorAll('section *')].map((e) => [e.localName, e.textContent])"), [["p", ask.text], ["button", "Send"], ["button", "<b>Don't</b>"]]);
  assert.deepEqual(await browser.evaluate("(({ backgroundColor, color, fontFamily }) => [backgroundColor, color, fontFamily])(getComputedStyle(document.querySelector('button')))"),
    [THEME["button-background"], THEME["button-foreground"], '"Segoe WPC"']);

  // A click that was already on its way when the question appeared is no answer, and a double click is neither two answers nor a tap.
  const before = phone.calls.length;
  const [yes, no] = await browser.evaluate("[...document.querySelectorAll('button')].map((e) => e.getBoundingClientRect()).map(({ x, y, width, height }) => [x + width / 2, y + height / 2])");
  await browser.mouse([yes]);
  await pause(CALM);
  await browser.mouse([no]);
  assert.equal(await visible(), "canvas");
  await browser.mouse([no]);
  await pause(300);
  assert.deepEqual(phone.calls.slice(before), [["answer", 7, false]]);

  provider.show({ ...RUNNING, ask: { ...ask, id: "8" } }, "");
  await pause(CALM);
  await browser.evaluate("globalThis.written = 0; new MutationObserver(() => written++).observe(document.body, { subtree: true, childList: true, characterData: true })");
  provider.show({ ...RUNNING, ask: { ...ask, id: "8" } }, "a change that has nothing to do with the question");
  assert.equal(await browser.evaluate("new Promise((done) => setTimeout(() => done(written), 50))"), 0); // a screen reader stays silent
  await browser.mouse([yes]);
  await lastCall("answer 8 true");
  provider.show(RUNNING, "");
  await until(async () => (await visible()) === "canvas", "the end of the question");
});

test("without an iPhone, a hint takes the place of the picture", { skip }, async () => {
  provider.show(undefined, undefined);
  await until(async () => (await visible()) === "p", "the hint");
  assert.match(await browser.evaluate("document.querySelector('body > p').textContent"), /not running/);
  provider.show(RUNNING, "");
  await until(async () => (await visible()) === "canvas", "the picture");
});

test("the page may not run or load anything else", { skip }, async () => {
  const tried = await browser.evaluate(`(async () => {
    const script = document.createElement("script");
    script.textContent = "globalThis.evil = true";
    document.body.append(script);
    const request = await fetch("/").then(() => "loaded", () => "stopped");
    return [Boolean(globalThis.evil), request];
  })()`);
  assert.deepEqual(tried, [false, "stopped"]);
  await until(() => complaints.length >= 2, "two complaints of the browser");
  assert.ok(complaints.splice(0).every((text) => /Content Security Policy/i.test(text)));
});
