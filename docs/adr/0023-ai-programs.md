# 23. MirrorHand enters itself in the settings of the AI programs

Status: proposed, 2026-12-23. Tested with the real Claude Code 2.1.354 and 2.1.355 and Codex 0.172.0, in settings folders of their own. For all other programs only the documentation was read.

## Context

One click shall connect MirrorHand with the AI programs on a PC. Until now the person types a command per program and adds lines to a file by hand.

The settings belong to the person and to other programs. They contain other servers, keys and comments, and some programs write them all the time. Every program has its own place and its own details.

Some programs have a command for this. We measured the two we could run:

| Question | `claude mcp add` | `codex mcp add` |
| --- | --- | --- |
| How long does it take? | 0.3 to 14 s | 4 to 10 s |
| What if the name exists? | It refuses, so an old path needs two commands | It writes a new entry and drops `tool_timeout_sec` and the permissions of single tools |
| What happens to the rest of the file? | The other servers stay. Claude Code writes its file its own way, as it does all the time | Two comments of another server were gone, Windows line ends and the byte order mark too |
| What if the file is locked? | It gives up after 14.6 s and saves nothing | not measured |

## Decision

- **MirrorHand edits the files itself**, for all programs in the same way. The commands have to be found first, can hang, lose something, and exist only for some of the programs.
- **Only the own entry changes.** Python can read TOML but not write it, and does not know JSON with comments. So `clients.py` finds the place in the text and changes only that. Then it reads the new text and compares: if anything else were different, it saves nothing.
- **In one go.** The new file is written next to the old one and takes its place, if the old one still says what MirrorHand has read. Windows refuses this step while anybody has the file open. We tried 12 combinations of access and sharing. So a program that is just writing loses nothing.
- **Claude Code has a lock**, a folder named `.claude.json.lock`. MirrorHand takes the same one. Claude Code takes over a lock that nobody has refreshed for 10 s, and so does MirrorHand.
- **An entry is ours** if it is named `mirrorhand` and its command starts MirrorHand. Any other entry with this name stays, and the person gets a message.
- **A copy** from before the first change stays in MirrorHand's folder until `disconnect`. Undo does not put it back as a whole, because that would throw away what others have changed since.
- **Installed** means that the settings folder of the program exists. A search for the program itself would miss Store apps and editor extensions, and without that folder there is nothing to connect.
- **Nobody loses a question.** MirrorHand writes no permission. [CLIENTS.md](../CLIENTS.md#allow-only-reading) shows how a person allows the reading tool only.
- **ChatGPT:** the new desktop app shares the settings of Codex and can start local servers. The website only reaches servers on the internet, and for ChatGPT Classic no way is documented. The entry says so.
- **VS Code:** the file of GitHub Copilot. `code --add-mcp` writes to the settings of the older agent, which Microsoft removes in February 2027.
- **Skills** are links to folders, one per skill, and only on demand. In Claude Code one link for the whole folder did not work.
- **The command is checked.** It has to be a Python that exists, then `-m mirrorhand.mcp`. AI programs start servers in the folder of the project, and an ordinary `python -m` runs modules from there. So any Python except the bundled one gets the full path of `mcp_server.py` instead. Entries that start another copy keep working, and `connect` replaces their command.

Considered and left out:

- A package such as `tomlkit`: one more part to ship, for one table at the end of a file.
- An extension for Claude Desktop (`.mcpb`): the person would have to open and confirm a file, for this one program.
- Visual Studio has a format of its own. For Zed, OpenCode and Cline the place on Windows is not documented. JetBrains IDEs were not looked at.
- Programs inside WSL, because they have a user folder of their own.

## Consequences

- The person has to restart most programs afterwards. The entry in `clients()` says how.
- A program that moves its settings needs a change in one function, `_known`. Two of the programs got new names in 2026.
- The tests start the real `claude` and `codex` if they are installed, with a temporary user folder and without a way to the internet. They never touch the settings of the person.
- Codex asks Windows for the user folder and ignores `USERPROFILE`. A test that forgets `CODEX_HOME` would change the real settings.
- An extension of MCP lets a server offer skills itself. [Claude Code](https://code.claude.com/docs/en/mcp) supports it from version 2.1.331 on. If enough programs do, the links are no longer needed.

## Limits

- Not started: Claude Desktop, ChatGPT, VS Code, Grok Build, Devin, Antigravity, Gemini CLI, Kiro and LM Studio. That they read the entry is only documented.
- Claude Code and Codex started a small double of the server and listed its tools. `mirrorhand/mcp.py` itself was not used, because it looks at the iPhone as soon as it starts.
- A program that keeps its settings in memory can write the old state back later. People have reported that of Claude Desktop, in the issues [34359](https://github.com/anthropics/claude-code/issues/34359), [32345](https://github.com/anthropics/claude-code/issues/32345) and [37286](https://github.com/anthropics/claude-code/issues/37286).
- Between the last look at the file and its replacement, somebody else's change can get lost. The two steps follow directly on each other. For Claude Code the lock prevents it.
- On a busy PC a program can stand still for longer than 10 s. We saw 12.9 s. Then its lock counts as abandoned although it is still there.
- The new file gets the access rights of its folder. A hard link becomes a file of its own.
- After a crash or a power cut in the middle, the settings are whole, but a file with the end `.new` can stay next to them. It contains the same as the settings.
- Links to single files were not tested, because this PC does not allow them. Links to folders were.
- The user folder for skills of Codex was not tested, because Codex would have used the real one. The folder of a project was.

## Sources

Read on 22 and 23 December 2026.

| Program | Documentation |
| --- | --- |
| Claude Code | [MCP](https://code.claude.com/docs/en/mcp), [folder](https://code.claude.com/docs/en/claude-directory), [permissions](https://code.claude.com/docs/en/permissions), [skills](https://code.claude.com/docs/en/skills), [desktop app](https://code.claude.com/docs/en/desktop) |
| Claude Desktop | [local servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers), [support article](https://support.claude.com/en/articles/10949351), [company policy](https://support.claude.com/en/articles/12622667), [Store version](https://github.com/anthropics/claude-code/issues/26073), [redirected folders](https://learn.microsoft.com/en-us/windows/msix/desktop/desktop-to-uwp-behind-the-scenes) |
| Codex, ChatGPT | [settings](https://learn.chatgpt.com/docs/config-file/config-reference.md), [Windows app](https://learn.chatgpt.com/docs/windows/windows-app.md), [skills](https://learn.chatgpt.com/docs/build-skills.md), [approvals](https://learn.chatgpt.com/docs/agent-approvals-security.md), [new desktop app](https://help.openai.com/en/articles/20001276-moving-to-the-new-chatgpt-desktop-app), [remote servers only](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) |
| VS Code, Copilot | [settings](https://code.visualstudio.com/docs/agents/reference/mcp-configuration), [approvals](https://code.visualstudio.com/docs/agents/run/approvals), [version 1.143](https://code.visualstudio.com/updates/v1_143), [fields](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference), [folder](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference) |
| Grok Build (Cursor) | [new name](https://grok.com/news/cursor-is-now-grok-build), [MCP](https://docs.grok.com/build/agents-window/mcp), [permissions](https://docs.grok.com/build/agents-window/reference/permissions.md) |
| Devin Desktop (Windsurf) | [new name](https://docs.devin.ai/desktop/devin-desktop-faq.md), [MCP](https://docs.devin.ai/desktop/cascade/mcp), [permissions](https://docs.devin.ai/cli/extensibility/mcp/configuration.md), [files](https://docs.devin.ai/federal/air-gapped/on-disk-formats.md) |
| Antigravity | [MCP](https://antigravity.google/docs/mcp.md), [permissions](https://antigravity.google/docs/permissions.md) |
| Gemini CLI | [MCP](https://geminicli.com/docs/tools/mcp-server/), [permissions](https://geminicli.com/docs/reference/policy-engine/), [successor](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/) |
| Kiro | [MCP](https://kiro.dev/docs/mcp/configuration/) |
| LM Studio | [MCP](https://lmstudio.ai/docs/app/mcp), [approvals](https://lmstudio.ai/blog/lmstudio-v0.3.17) |
