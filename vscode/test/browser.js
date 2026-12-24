// SPDX-License-Identifier: FSL-1.1-MIT
/** Microsoft Edge without a window, for the page inside the view: own profile, no internet, driven over its debugging connection. */
"use strict";

const { spawn } = require("node:child_process");
const { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { until } = require("./help");

const EDGE = ["ProgramFiles(x86)", "ProgramFiles"].map((name) => path.join(process.env[name] ?? "", "Microsoft/Edge/Application/msedge.exe")).find(existsSync);

const PROFILE = "mirrorhand-vscode-edge-"; // folder in the temporary folder

/** Deletes profiles. On a busy PC, Edge takes up to a minute to end and holds its files until then: the next run gets them. */
function clean() {
  for (const name of readdirSync(tmpdir()).filter((entry) => entry.startsWith(PROFILE))) {
    try {
      rmSync(path.join(tmpdir(), name, "lockfile"), { force: true }); // fails as long as a browser uses the profile
      rmSync(path.join(tmpdir(), name), { recursive: true, force: true });
    } catch { /* later */ }
  }
}

class Browser {
  #process;
  #line;
  #number = 0;
  #waiting = new Map();
  #listeners = {};

  async start() {
    clean();
    const profile = mkdtempSync(path.join(tmpdir(), PROFILE));
    this.#process = spawn(EDGE, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run", "--no-default-browser-check", "--disable-sync",
      "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-domain-reliability", "--mute-audio",
      "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore", windowsHide: true });
    const file = path.join(profile, "DevToolsActivePort");
    const port = await until(() => existsSync(file) && Number(readFileSync(file, "utf8").split("\n")[0]), "the start of Edge", 60);
    const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    this.#line = new WebSocket(tabs.find(({ type }) => type === "page").webSocketDebuggerUrl);
    this.#line.addEventListener("message", ({ data }) => this.#receive(JSON.parse(data)));
    this.#line.addEventListener("close", () => { // else whoever still waits for an answer would wait for ever
      for (const { reject } of this.#waiting.values()) reject(new Error("Edge has ended"));
      this.#waiting.clear();
    });
    await new Promise((resolve, reject) => { this.#line.addEventListener("open", resolve); this.#line.addEventListener("error", reject); });
  }

  #receive({ id, error, result, method, params }) {
    if (method) this.#listeners[method]?.(params);
    const { resolve, reject } = this.#waiting.get(id) ?? {};
    this.#waiting.delete(id);
    if (error) reject(new Error(error.message));
    else resolve?.(result);
  }

  on(method, listener) {
    this.#listeners[method] = listener;
  }

  send(method, params = {}) {
    this.#number += 1;
    this.#line.send(JSON.stringify({ id: this.#number, method, params }));
    return new Promise((resolve, reject) => { this.#waiting.set(this.#number, { resolve, reject }); });
  }

  /** The value of an expression in the page. */
  async evaluate(expression) {
    const { result, exceptionDetails } = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  }

  /** Presses a button of the mouse at the first of the points, moves to the others and lets go at the last one. */
  async mouse(points, { ms = 0, button = "left" } = {}) {
    const [x, y] = points[0];
    await this.send("Input.dispatchMouseEvent", { type: "mousePressed", x, y, button, clickCount: 1 });
    for (const [a, b] of points.slice(1)) await this.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: a, y: b, button, buttons: 1 });
    if (ms) await new Promise((resolve) => { setTimeout(resolve, ms); });
    const [c, d] = points.at(-1);
    await this.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: c, y: d, button, clickCount: 1 });
  }

  async close() {
    await this.send("Browser.close").catch(() => {}); // it may be gone before it has answered
    this.#line.close();
    this.#process.kill();
    clean();
  }
}

module.exports = { Browser, EDGE };
