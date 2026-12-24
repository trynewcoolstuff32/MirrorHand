# MirrorHand for VS Code

Your iPhone in the side bar of VS Code: see it, tap it, run skills on it and test the website you are building.

## What it does

- **Live picture:** a click taps, holding the button down is a long press, dragging swipes.
- **Test on My iPhone:** finds the development server of your project, opens the website on the iPhone, checks it and shows the report as a new document.
- **Run Skill:** asks for the inputs of the skill and runs it. Skills are what the studio of MirrorHand calls Automations. The cancel button in the message also ends it on the iPhone.
- **Pause AI, Resume AI:** stop the AI agent and let it go on. A click on the picture does not pause it. As long as the AI is paused, clicks here do not reach the iPhone either.
- **Questions of an AI:** they appear above the picture, for example before it sends a message. The status bar turns yellow meanwhile.
- **Report a Bug:** a finished report in Markdown as a new document. Nothing is sent.
- **Status bar:** what the iPhone or the AI is doing. A click opens the view. Without MirrorHand it is hidden.

The texts are in English and German.

## What it needs

- MirrorHand running on the same Windows PC. The extension finds it by itself, also if you start it later.
- VS Code 1.90 or newer.

## Install

1. Open the command palette with `Ctrl+Shift+P`.
2. Run **Developer: Install Extension from Location...** and choose this folder, `vscode`.

VS Code uses the folder where it is, so keep it. There is nothing to build and nothing to download.

## How it finds the development server

It looks at the addresses in `launch.json`, at the ports in the scripts of every `package.json` and at the usual ports of the tools used there. If none of them answers, it tries ten common ports, such as 3000, 5173 and 8080. If there are several websites, you choose. If there is none, you type the address, and it is remembered for this project. Only addresses on this PC are asked.

In a folder that you have not trusted, the project itself is not read.

## If something does not work

- **«MirrorHand is not running»** although it is: the extension reads `%USERPROFILE%\.mirrorhand\api.json`. Check whether the file exists.
- **A click does nothing:** for 0.7 s after something in the view has moved, clicks do not count. Otherwise a click meant for the picture could answer a question that has just appeared.
- **The website is not found:** its server answers with an error at the address without a path. Type the full address once.

## For developers

Plain JavaScript without packages. `client.js` speaks the [local API](../docs/API.md) and works without VS Code, for your own programs too. `devserver.js` finds the server, `view.js` is the view, `media/` the page inside it, `extension.js` connects them.

The tests need Node 24, Python with Pillow and Microsoft Edge, which stays invisible:

```
node --test --test-force-exit "test/*.test.js"
```

They use the real API with an invented iPhone behind it. VS Code itself is replaced by `test/vscode.js`.

Not tried yet: the extension in a VS Code window, and VS Code 1.90. The code runs with the Node inside VS Code 1.151, and its calls match the types of that version.
