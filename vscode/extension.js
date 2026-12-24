// SPDX-License-Identifier: FSL-1.1-MIT
/** MirrorHand in VS Code: the state, the live picture, skills and website tests. MirrorHand itself runs on its own. */
"use strict";

const vscode = require("vscode");
const { call, events, forever } = require("./client");
const { find } = require("./devserver");
const { PhoneView } = require("./view");

const { commands, l10n, window, workspace } = vscode;

/** Text from outside for a message or a label of VS Code, which turns [text](command:…) into a link and $(name) into an icon. */
const plain = (text) => text.replaceAll("](", "] (").replaceAll("$(", "$ (");

/** Codicon and words for a state. */
function describe({ state, who, text }) {
  switch (state) {
    case "ready": return ["device-mobile", l10n.t("iPhone ready")];
    case "ai": return ["loading~spin", plain(`${who} ${text}`)];
    case "approval": return ["question", l10n.t("{0} has a question", plain(who))];
    case "human": return ["debug-pause", l10n.t("AI paused")];
    default: return ["debug-disconnect", l10n.t("iPhone not connected")];
  }
}

function tell(error) {
  if (error.name === "AbortError") return; // the human has cancelled it
  const message = error.code === "NOT_RUNNING" ? l10n.t("MirrorHand is not running on this PC.") : plain(error.message);
  window.showErrorMessage(`MirrorHand: ${message}`);
}

/** Work that may take long. Cancelling it here ends it on the iPhone, too. */
function long(title, route, body) {
  const options = { location: vscode.ProgressLocation.Notification, title, cancellable: true };
  return window.withProgress(options, (_, token) => {
    const cancel = new AbortController();
    token.onCancellationRequested(() => cancel.abort());
    return call("POST", route, { body, signal: cancel.signal });
  });
}

async function open(content) {
  await window.showTextDocument(await workspace.openTextDocument({ language: "markdown", content }));
}

async function runSkill() {
  const { skills } = await call("GET", "skills");
  if (!skills.length) return window.showInformationMessage(l10n.t("There are no skills yet. Record one in MirrorHand by doing it once on the iPhone."));
  const items = skills.map(({ name, description, inputs }) => ({ label: name, detail: plain(description), inputs }));
  const skill = await window.showQuickPick(items, { placeHolder: l10n.t("Which skill should run on the iPhone?") });
  if (!skill) return undefined;
  const inputs = {};
  for (const [name, prompt] of Object.entries(skill.inputs ?? {})) {
    inputs[name] = await window.showInputBox({ title: plain(`${skill.label}: ${name}`), prompt: plain(prompt), ignoreFocusOut: true });
    if (inputs[name] === undefined) return undefined;
  }
  const { done, text } = await long(l10n.t("Skill {0} is running", skill.label), `skills/${encodeURIComponent(skill.label)}/run`, { inputs });
  return done ? window.showInformationMessage(plain(text)) : window.showWarningMessage(plain(text));
}

/** What the project says about its development server. A project that is not trusted does not get a say. */
async function hints() {
  if (!workspace.isTrusted) return [[], []];
  const files = await workspace.findFiles("**/package.json", "**/node_modules/**", 20);
  const manifests = await Promise.all(files.map(async (file) => {
    try {
      return Object(JSON.parse(Buffer.from(await workspace.fs.readFile(file)).toString("utf8")));
    } catch {
      return {}; // somebody is just writing it
    }
  }));
  return [manifests, Object.values(workspace.getConfiguration("launch").get("configurations") ?? {}).map((entry) => entry?.url)];
}

async function testSite(memory) {
  const last = memory.get("site");
  const [manifests, launch] = await hints();
  const sites = await window.withProgress({ location: vscode.ProgressLocation.Window, title: l10n.t("Looking for the development server") },
    () => find(manifests, [last, ...launch]));
  let [site] = sites;
  if (sites.length > 1) {
    const items = sites.map(({ url, title }) => ({ label: url, description: plain(title), url }));
    site = await window.showQuickPick(items, { placeHolder: l10n.t("Which website should be tested?") });
  } else if (!site) {
    const prompt = l10n.t("No development server answers. Start it, or enter the address of the website.");
    site = { url: await window.showInputBox({ prompt, value: last ?? "http://localhost:3000/", ignoreFocusOut: true }) };
  }
  if (!site?.url) return;
  await memory.update("site", site.url);
  const { text } = await long(l10n.t("Testing {0} on the iPhone", plain(site.url)), "site", { url: site.url });
  await open(text);
}

async function reportBug() {
  const title = await window.showInputBox({ prompt: l10n.t("What went wrong?"), ignoreFocusOut: true });
  if (title !== undefined) await open((await call("POST", "report", { body: { title } })).text);
}

function activate(context) {
  const bar = window.createStatusBarItem("mirrorhand.state", vscode.StatusBarAlignment.Left);
  bar.name = "MirrorHand";
  bar.command = "mirrorhand.phone.focus";
  const view = new PhoneView(context.extensionUri, tell);

  /** state: as in GET /v1/status, undefined as long as MirrorHand is not running. */
  const show = (state) => {
    const [icon, words] = state ? describe(state) : [];
    bar.text = `$(${icon}) ${words?.length > 50 ? `${words.slice(0, 49)}…` : words}`;
    bar.tooltip = `MirrorHand: ${words}`;
    bar.backgroundColor = state?.ask ? new vscode.ThemeColor("statusBarItem.warningBackground") : undefined;
    if (state) bar.show();
    else bar.hide();
    commands.executeCommand("setContext", "mirrorhand.running", Boolean(state));
    commands.executeCommand("setContext", "mirrorhand.paused", Boolean(state?.paused || state?.state === "human"));
    view.show(state, words);
  };

  const end = new AbortController();
  forever(async () => {
    let running = false;
    try {
      for await (const [kind, data] of events(end.signal)) {
        if (kind !== "state") continue;
        running = true;
        show(data);
      }
    } finally {
      if (running) show();
    }
  }, end.signal);

  const actions = {
    pause: () => call("POST", "pause"),
    resume: () => call("POST", "resume"),
    runSkill,
    testSite: () => testSite(context.workspaceState),
    reportBug,
  };
  for (const [name, action] of Object.entries(actions)) {
    context.subscriptions.push(commands.registerCommand(`mirrorhand.${name}`, () => action().catch(tell)));
  }
  context.subscriptions.push(bar, window.registerWebviewViewProvider("mirrorhand.phone", view), { dispose: () => end.abort() });
}

module.exports = { activate };
