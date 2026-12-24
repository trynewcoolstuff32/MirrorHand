// SPDX-License-Identifier: FSL-1.1-MIT
/** Stands in for VS Code in the tests. It remembers what the extension shows; the tests answer for the human. */
"use strict";

const { EventEmitter } = require("node:events");
const { readFile } = require("node:fs/promises");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

class Uri {
  constructor(fsPath) {
    this.fsPath = fsPath;
  }
  static joinPath = (uri, ...parts) => new Uri(path.join(uri.fsPath, ...parts));
  toString() {
    return pathToFileURL(this.fsPath).href;
  }
}

const seen = { messages: [], questions: [], documents: [], titles: [], context: {}, commands: {}, bar: { shown: false } };
const human = { answers: [], cancel: false }; // answers: what the next questions get, in order

const ask = async (kind, about, options) => {
  seen.questions.push({ kind, about, ...options });
  const answer = human.answers.shift();
  return typeof answer === "function" ? answer(about) : answer;
};
const say = (kind) => async (text) => void seen.messages.push([kind, text]);

/** The view of a webview, as the extension gets it. What it posts arrives as VS Code would deliver it. */
function createView() {
  const events = new EventEmitter();
  const on = (name) => (listener) => events.on(name, listener);
  return {
    visible: true, events,
    onDidChangeVisibility: on("visibility"),
    onDidDispose: on("dispose"),
    webview: {
      cspSource: "https://*.vscode-cdn.net",
      asWebviewUri: (uri) => `https://file.vscode-cdn.net/${path.basename(uri.fsPath)}`,
      onDidReceiveMessage: on("received"),
      postMessage: async (message) => events.emit("posted", message.picture ? message : JSON.parse(JSON.stringify(message))),
    },
  };
}

module.exports = {
  // For the tests
  seen, human, createView,

  // What the extension uses
  Uri,
  ThemeColor: class { constructor(id) { this.id = id; } },
  StatusBarAlignment: { Left: 1 },
  ProgressLocation: { Window: 10, Notification: 15 },
  env: { language: "en" },
  l10n: { t: (text, ...values) => text.replace(/\{(\d)\}/g, (_, i) => values[i]) },
  commands: {
    registerCommand: (name, action) => {
      seen.commands[name] = action;
      return { dispose: () => delete seen.commands[name] };
    },
    executeCommand: async (_, key, value) => void (seen.context[key] = value),
  },
  window: {
    createStatusBarItem: () => Object.assign(seen.bar, { show: () => (seen.bar.shown = true), hide: () => (seen.bar.shown = false), dispose() {} }),
    registerWebviewViewProvider: (_, provider) => {
      seen.provider = provider;
      return { dispose() {} };
    },
    showInformationMessage: say("information"),
    showWarningMessage: say("warning"),
    showErrorMessage: say("error"),
    showQuickPick: (items, options) => ask("pick", items, options),
    showInputBox: ({ value, ...options }) => ask("input", value, options),
    showTextDocument: async (document) => void seen.documents.push(document),
    withProgress: async ({ title, cancellable }, task) => {
      seen.titles.push(title);
      return task({}, { onCancellationRequested: (listener) => cancellable && human.cancel && setTimeout(listener, 200) });
    },
  },
  workspace: {
    isTrusted: true,
    files: [], // package.json files of the opened project
    launch: undefined, // «configurations» in its launch.json
    findFiles: async () => module.exports.workspace.files.map((file) => new Uri(file)),
    fs: { readFile: async (uri) => new Uint8Array(await readFile(uri.fsPath)) },
    getConfiguration: () => ({ get: () => module.exports.workspace.launch }),
    openTextDocument: async (document) => document,
  },
};
