// SPDX-License-Identifier: FSL-1.1-MIT
"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
require("./help");
const { seen, Uri } = require("vscode");
const { activate } = require("../extension");

const read = (name) => readFileSync(path.join(__dirname, "..", name), "utf8");
const manifest = JSON.parse(read("package.json"));
const { commands, menus, views } = manifest.contributes;
const sorted = (list) => [...new Set(list)].sort();

test("every text is there in English and German", () => {
  const titles = sorted(Array.from(read("package.json").matchAll(/"%(\w+)%"/g), (match) => match[1]));
  for (const name of ["package.nls.json", "package.nls.de.json"]) assert.deepEqual(Object.keys(JSON.parse(read(name))).sort(), titles, name);

  const german = JSON.parse(read("l10n/bundle.l10n.de.json"));
  const used = Array.from((read("extension.js") + read("view.js")).matchAll(/l10n\.t\("((?:[^"\\]|\\.)+)"/g), (match) => match[1]);
  assert.deepEqual(Object.keys(german).sort(), sorted(used));
  for (const [text, translation] of Object.entries(german)) {
    assert.deepEqual(translation.match(/\{\d\}/g), text.match(/\{\d\}/g), text);
    assert.ok(!translation.includes("\u00df"), translation); // Swiss spelling
  }
});

test("the manifest and the program name the same things", () => {
  const context = { extensionUri: new Uri(__dirname), subscriptions: [], workspaceState: undefined };
  activate(context);
  const names = commands.map(({ command }) => command);
  assert.deepEqual(names.toSorted(), Object.keys(seen.commands).sort());
  assert.deepEqual(views[manifest.contributes.viewsContainers.activitybar[0].id].map(({ id }) => `${id}.focus`), [seen.bar.command]);
  const program = read("extension.js");
  for (const { command, when } of Object.values(menus).flat()) {
    assert.ok(names.includes(command), command);
    for (const [key] of when.matchAll(/mirrorhand\.\w+/g)) assert.ok(program.includes(`"${key}"`), key);
  }
  for (const item of context.subscriptions) item.dispose();
});

test("nothing has to be downloaded", () => {
  assert.deepEqual(Object.keys(manifest).filter((key) => /depend|scripts/i.test(key)), []);
});
