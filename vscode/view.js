// SPDX-License-Identifier: FSL-1.1-MIT
/** The view with the live picture. What the mouse does on it, a finger does on the iPhone. */
"use strict";

const { randomBytes } = require("node:crypto");
const { Uri, env, l10n } = require("vscode");
const { call, forever, pictures } = require("./client");

const WIDTH = 500; // of the picture, for every coordinate of MirrorHand
const FPS = 10;

/** A movement of the mouse as a step. ms: how long the button was down. */
function step({ from, to, ms }) {
  const [x1, y1, x2, y2] = [...from, ...to].map(Math.round);
  if (Math.hypot(x2 - x1, y2 - y1) >= 10) return `swipe ${x1} ${y1} ${x2} ${y2} ms=${Math.round(Math.min(Math.max(ms, 50), 3000))}`;
  return ms < 500 ? `tap ${x1} ${y1}` : `hold ${x1} ${y1} s=${Math.min(ms / 1000, 5).toFixed(1)}`;
}

class PhoneView {
  #media;
  #tell;
  #view;
  #state;
  #words;
  #reel; // ends the live picture
  #picture; // the newest one
  #fresh = false; // the page has not got it yet
  #busy; // the page is still drawing the last one, or loading
  #turn = Promise.resolve(); // one movement after the other

  /** tell(error) explains to the human what went wrong. */
  constructor(extension, tell) {
    this.#media = Uri.joinPath(extension, "media");
    this.#tell = tell;
  }

  resolveWebviewView(view) {
    this.#view = view;
    this.#busy = true;
    view.webview.options = { enableScripts: true, localResourceRoots: [this.#media] };
    view.webview.onDidReceiveMessage((message) => this.#receive(message));
    view.onDidChangeVisibility(() => this.#film());
    view.onDidDispose(() => {
      this.#view = undefined;
      this.#film();
    });
    view.webview.html = this.#page(view.webview);
    this.#film();
  }

  /** state: as in GET /v1/status, undefined without MirrorHand. words: the same for the title of the view. */
  show(state, words) {
    this.#state = state;
    this.#words = words;
    this.#refresh();
  }

  #refresh() {
    if (!this.#view) return;
    const { phone, ask } = this.#state ?? {};
    let hint = "";
    if (!this.#state) hint = l10n.t("MirrorHand is not running. Start it on this PC, and the iPhone appears here.");
    else if (!phone?.picture) hint = l10n.t("No picture yet. On the iPhone, open Control Center, tap Screen Mirroring and choose MirrorHand.");
    this.#view.description = this.#words;
    this.#view.badge = ask ? { value: 1, tooltip: ask.text } : undefined;
    this.#view.webview.postMessage({ hint, ask });
  }

  /** The picture runs only while somebody can see it. */
  #film() {
    this.#reel?.abort();
    const { signal } = (this.#reel = new AbortController());
    if (!this.#view?.visible) return;
    forever(async () => {
      for await (const picture of pictures(WIDTH, FPS, signal)) {
        this.#picture = picture;
        this.#fresh = true;
        this.#send();
      }
    }, signal);
  }

  /** The next picture, but only once the page has drawn the one before: a slow window must not fall behind the iPhone. */
  #send() {
    if (this.#busy || !this.#fresh) return;
    this.#busy = true;
    this.#fresh = false;
    this.#view?.webview.postMessage({ picture: new Uint8Array(this.#picture).buffer }); // VS Code carries an ArrayBuffer without turning it into text
  }

  #receive({ loaded, movement, answer }) {
    if (movement) {
      this.#turn = this.#turn.then(() => call("POST", "act", { body: { steps: step(movement), who: "VS Code" } })).catch(this.#tell);
    } else if (answer) {
      call("POST", "answer", { body: answer }).catch((error) => {
        this.#tell(error);
        this.#refresh(); // the page has taken the question away already
      });
    } else {
      if (loaded) { // VS Code throws the page away whenever it is hidden
        this.#refresh();
        this.#fresh = Boolean(this.#picture);
      }
      this.#busy = false;
      this.#send();
    }
  }

  #page(webview) {
    const nonce = randomBytes(16).toString("base64");
    const file = (name) => webview.asWebviewUri(Uri.joinPath(this.#media, name));
    return `<!DOCTYPE html>
<html lang="${env.language}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}'">
<meta name="viewport" content="width=device-width">
<title>iPhone</title>
<link rel="stylesheet" href="${file("page.css")}">
</head>
<body>
<section role="alert" hidden><p></p><button></button><button class="secondary"></button></section>
<p role="status"></p>
<main><canvas role="img" aria-label="iPhone" hidden></canvas></main>
<script nonce="${nonce}" src="${file("page.js")}"></script>
</body>
</html>`;
  }
}

module.exports = { PhoneView, step };
