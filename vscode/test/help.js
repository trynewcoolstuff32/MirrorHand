// SPDX-License-Identifier: FSL-1.1-MIT
/** For all tests: MirrorHand with an invented iPhone behind the real API, and the stand-in for VS Code. */
"use strict";

const { spawn } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const { registerHooks } = require("node:module");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { setTimeout: pause } = require("node:timers/promises");
const { pathToFileURL } = require("node:url");

registerHooks({
  resolve: (name, context, next) => (name === "vscode" ? { url: pathToFileURL(path.join(__dirname, "vscode.js")).href, format: "commonjs", shortCircuit: true } : next(name, context)),
});

const home = mkdtempSync(path.join(tmpdir(), "mirrorhand-vscode-"));
process.env.MIRRORHAND_HOME = home;
process.on("exit", () => rmSync(home, { recursive: true, force: true }));

/** Starts tests/api_double.py. calls: what has reached the iPhone so far, set(state): changes its state, stop(): ends it. */
async function start() {
  const cwd = path.join(__dirname, "..", ".."); // from there, coverage.py knows which files to leave out
  const child = spawn(process.env.PYTHON || "python", ["-X", "utf8", "tests/api_double.py"], { cwd, stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
  const calls = [];
  const ready = new Promise((resolve, reject) => {
    child.once("exit", () => reject(new Error("api_double.py has ended")));
    createInterface(child.stdout).on("line", (line) => (line === "ready" ? resolve() : calls.push(JSON.parse(line))));
  });
  await ready;
  return {
    calls,
    set: (state) => child.stdin.write(`${JSON.stringify(state)}\n`),
    stop: () => new Promise((resolve) => {
      child.once("exit", resolve);
      child.stdin.end();
    }),
  };
}

/** Waits until check() returns something. */
async function until(check, what = check, seconds = 10) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await pause(10)) {
    const found = await check();
    if (found) return found;
  }
  throw new Error(`never happened: ${what}`);
}

module.exports = { home, pause, start, until };
