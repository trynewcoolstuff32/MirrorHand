// SPDX-License-Identifier: FSL-1.1-MIT
/** Finds the development server of a project. Knows nothing about VS Code. */
"use strict";

// The port each tool takes if nobody tells it otherwise. If it is taken, most of them try the next one.
const TOOLS = {
  vite: 5173, "@sveltejs/kit": 5173, next: 3000, nuxt: 3000, "react-scripts": 3000, "@docusaurus/core": 3000, astro: 4321, "@angular/cli": 4200,
  "@vue/cli-service": 8080, "webpack-dev-server": 8080, "@11ty/eleventy": 8080, "http-server": 8080, gatsby: 8000, parcel: 1234, expo: 8081,
};
const USUAL = [3000, 5173, 8080, 8000, 4200, 4321, 5000, 5500, 1313, 1234];
const PATIENCE = 10_000; // ms: some servers translate the whole page before they answer for the first time

const address = (port) => `http://localhost:${port}/`;

/** Addresses the project itself points to. manifests: its package.json files, known: addresses from other places. */
function guess(manifests, known) {
  const local = known.filter((url) => /^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/.test(url));
  const ports = manifests.flatMap(({ scripts, dependencies, devDependencies }) => {
    const written = Object.values(scripts ?? {}).join("\n").matchAll(/(?:--port[= ]|-p |\bPORT=)(\d+)/g);
    const used = Object.keys({ ...dependencies, ...devDependencies }).filter((name) => Object.hasOwn(TOOLS, name));
    return [...Array.from(written, (match) => Number(match[1])), ...used.flatMap((name) => [0, 1, 2].map((more) => TOOLS[name] + more))];
  });
  return [...new Set([...local, ...ports.filter((port) => port > 0 && port < 65536).map(address)])];
}

/** The website at an address as {url, title}, or nothing if none answers. */
async function look(url) {
  try {
    const response = await fetch(url, { redirect: "manual", headers: { Accept: "text/html" }, signal: AbortSignal.timeout(PATIENCE) });
    const title = /<title[^>]*>([^<]*)/i.exec(await response.text())?.[1].trim() ?? "";
    const website = response.headers.has("location") || response.headers.get("content-type")?.startsWith("text/html");
    return website && response.status < 400 ? { url, title } : undefined;
  } catch {
    return undefined;
  }
}

/** The websites that are running: those the project points to, otherwise those on the usual ports. */
async function find(manifests, known) {
  for (const urls of [guess(manifests, known), USUAL.map(address)]) {
    const found = (await Promise.all(urls.map(look))).filter(Boolean);
    if (found.length) return found;
  }
  return [];
}

module.exports = { find, guess };
