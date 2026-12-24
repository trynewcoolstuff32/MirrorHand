# AI programs

`mirrorhand/clients.py` finds the AI programs on this PC, enters MirrorHand there as an MCP server and takes it out again. [Decision 23](adr/0023-ai-programs.md) has the reasons, the measurements and the sources.

**Tried with the real programs:** Claude Code 2.1.354 and 2.1.355 and Codex 0.172.0, each with a settings folder of its own and without signing in. On 24 December 2026, Codex 0.172.0 also used a real iPhone, signed in with ChatGPT: three sums in the Calculator, all with the right result. The last one took three calls of `act` and 51 s. Everything about the other programs comes from their documentation, read on 22 and 23 December 2026. No program with a window was started.

## Programs

| `id` | Program | File | Afterwards |
| --- | --- | --- | --- |
| `claude-code` | Claude Code on the command line and in the Code tab of the desktop app | `~\.claude.json` | start a new session |
| `claude-desktop` | Claude Desktop, from the website or from the Microsoft Store | `claude_desktop_config.json` in `%APPDATA%\Claude`, or in the private folder of the Store app | quit completely, start again |
| `codex` | Codex on the command line, in the desktop app and in editors | `~\.codex\config.toml` | start again, in an editor reload the window |
| `chatgpt` | ChatGPT for the desktop, the new app | the file of Codex | quit completely, start again |
| `vscode` | GitHub Copilot in VS Code 1.143 or newer and on the command line | `~\.copilot\mcp-config.json` | start a new chat |
| `cursor` | Grok Build, called Cursor until 30 November 2026 | `~\.cursor\mcp.json` | start again |
| `windsurf` | Devin Desktop, called Windsurf until 2 June 2026 | `%APPDATA%\devin\mcp_config.json`, older versions `~\.codeium\windsurf\mcp_config.json` | start again |
| `antigravity` | Antigravity, the app and the command line | `~\.gemini\config\mcp_config.json` | start again, on the command line `/mcp` |
| `gemini` | Gemini CLI | `~\.gemini\settings.json` | start again |
| `kiro` | Kiro | `~\.kiro\settings\mcp.json` | nothing |
| `lmstudio` | LM Studio | `~\.lmstudio\mcp.json` | start again |

All files are JSON with the servers under `mcpServers`, except the one of Codex, which is TOML with `[mcp_servers.<name>]`. They apply to the whole user, not to a single project.

- A program counts as installed once it has been started, because only then it has a folder for its settings. A removed program stays in the list as long as that folder is there.
- `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `COPILOT_HOME` are followed if MirrorHand sees them. It does not see a variable that is only set in the profile of a terminal.
- **ChatGPT Classic and the ChatGPT website cannot use MirrorHand.** For the older app nothing about programs on the same PC is documented, and the website only connects to servers on the internet. The entry `chatgpt` says so, and it counts as installed only if the new app is there.
- Programs inside WSL have their own settings and are not found.

## Functions

```python
clients(command)            # list of dicts: id, name, installed, connected, outdated, problem, files, skills, restart, note
connect("codex", command)   # the same dict, as it is afterwards
disconnect("codex")
connect_all(command)        # all that are installed; one that fails does not stop the others and names its reason in problem
share_skills("codex")       # off until somebody calls it; on=False takes the links away again
```

- `command` is what `own_command()` returns. For the installed MirrorHand that is `[r"C:\...\python.exe", "-m", "mirrorhand.mcp"]`, from the source it is a Python and the full path of `mcp_server.py`. `connect` raises a `ValueError` for anything else. The AI program will run it with the rights of the person, so it must never come from a request.
- `outdated` means that an entry of MirrorHand has another path, lacks something or is switched off. `connect` puts it right.
- `restart` and `note` are texts for the person, as `{"en", "de"}`. `note` can be `None`.
- Only a click of the person calls `connect`, `disconnect` and `share_skills`. A call can take 15 s if another program holds the file, so it does not belong in the thread of a window.
- Before MirrorHand is removed: call `disconnect(id)` for every entry of `clients()`, also if `connected` is `False`. There can still be an entry for a single folder, or in one of two places. Where `skills` is `True`, also call `share_skills(id, on=False)`.

### The command has to be safe in a foreign folder

AI programs start their servers in the folder of the current project. An ordinary `python -m mirrorhand.mcp` looks there first, so a downloaded project with a folder `mirrorhand` or a file `json.py` would run its own code. We tried it: it does.

The Python that comes with MirrorHand is not affected, because of its file `python313._pth`. Any other one gets `mcp_server.py` with its full path: for a script, Python looks for modules in the folder of the script. `connect` refuses such a Python with `-m`.

The server must not depend on environment variables such as `MIRRORHAND_HOME`. AI programs hand only a few of them on.

## What changes in the settings

```json
{"mcpServers": {"mirrorhand": {"command": "C:\\...\\python.exe", "args": ["-m", "mirrorhand.mcp"]}}}
```

```toml
[mcp_servers.mirrorhand]
command = "C:\\...\\python.exe"
args = ["-m", "mirrorhand.mcp"]
tool_timeout_sec = 180
```

A call of a tool can take up to 3 minutes. Codex gives up after 60 s and Copilot after 30 s, so both get a longer limit.

- **Everything else stays:** other servers, comments, order, indentation, line ends, the byte order mark and settings MirrorHand does not know. The new text is read once more before it is saved. If anything but the own entry were different, nothing is saved.
- **An older entry of MirrorHand** gets the new command, also one that starts `mcp_server.py` from another folder. What the person has added to it stays, such as a permission. Entries that `claude mcp add` has made for a single folder are included, because they would win there.
- **Another server named `mirrorhand`** stays as it is. `connect` stops with `NAME_TAKEN`.
- **In one go:** no program ever sees half a file. If somebody else saves the file meanwhile, MirrorHand begins again with the new content. For Claude Code it takes the lock that Claude Code itself uses.
- **A copy** of the file from before goes to `~\.mirrorhand\backup`. It can contain keys of other servers and is as well protected as the original, by the user folder. `disconnect` deletes it. If somebody has taken the entry out by hand, the removal of MirrorHand deletes it, also when the settings stay.
- **Undo** takes only the own entry out. If nobody else has changed the file since then, it is the old one again, byte for byte. A file that did not exist before disappears.

## Allow only reading

Most programs ask before they call a tool. MirrorHand never changes that. Whoever wants fewer questions can allow `look`, which only reads the screen. For `zoom` it works the same way.

**Leave the question for `act` on.** It taps, types and sends. Settings for all tools of a server include it: `mcp__mirrorhand__*`, `mirrorhand:*`, `mcp(mirrorhand/*)`, `trust` in Gemini CLI, and `default_tools_approval_mode = "approve"` in Codex.

| Program | How to allow `look` |
| --- | --- |
| Claude Code | `/permissions`, or in `~\.claude\settings.json`: `{"permissions": {"allow": ["mcp__mirrorhand__look"]}}` |
| Claude Desktop | allow it for good when Claude asks for `look`. The official pages do not describe this choice |
| Codex, ChatGPT | in `config.toml`: `[mcp_servers.mirrorhand.tools.look]` and below it `approval_mode = "approve"`. Or in the entry itself `default_tools_approval_mode = "writes"`, then Codex asks before `act` and not before `look` and `zoom` |
| VS Code | choose «Always Allow» when it asks for `look`. «Chat: Manage Tool Approval» takes it back |
| Copilot on the command line | start it with `--allow-tool='mirrorhand(look)'` |
| Grok Build | `~\.cursor\permissions.json`: `{"mcpAllowlist": ["mirrorhand:look"]}`. It applies only if Run Mode is on |
| Devin | `%APPDATA%\devin\config.json`: `{"permissions": {"allow": ["mcp__mirrorhand__look"]}}` |
| Antigravity | `~\.gemini\antigravity-cli\settings.json`: `{"permissions": {"allow": ["mcp(mirrorhand/look)"]}}` |
| Gemini CLI | a file `~\.gemini\policies\mirrorhand.toml` with `[[rule]]`, `mcpName = "mirrorhand"`, `toolName = "look"`, `decision = "allow"`, `priority = 200` |
| Kiro | in the entry: `"autoApprove": ["look"]` |
| LM Studio | choose to always allow this tool when it asks for `look` |

These lines are from the documentation. We have not tried them.

A permission inside the entry, as with Codex and Kiro, goes away with `disconnect`. One in another file stays until the person removes it.

## Skills of MirrorHand

Skills are in `~\.mirrorhand\skills`, in the format of Claude and Codex. The documentation of both names no setting for a further folder. Both follow links, so `share_skills` puts one link per skill into the folder of the program:

| `id` | Folder |
| --- | --- |
| `claude-code` | `~\.claude\skills` |
| `codex`, `chatgpt` | `~\.agents\skills` |

- Off by default. After a new skill, call it again.
- A skill that is already there under the same name stays. `share_skills` returns these names.
- The links need no administrator. A change in MirrorHand applies in both places at once.
- **Deleting a link can delete the skill itself.** We tried 9 ways in PowerShell 5.1, cmd, Node, Python and Git Bash. One did it: `rm -rf` in Git Bash with a `/` at the end. `share_skills(id, on=False)` removes only the links.

Claude Code follows such links: we tried it. For Codex we tried it with the skills folder of a project. Its folder for the user is documented to work the same way.

## By hand

Every program that starts MCP servers over stdio can use the same command and arguments. These are not in the list:

| Program | Why | What to do |
| --- | --- | --- |
| Visual Studio | has its own format | `%USERPROFILE%\.mcp.json`, key `servers` |
| Zed, OpenCode, Cline | the place of the file on Windows is not documented | add the server in the settings of the program |
| JetBrains IDEs | not looked at | add the server in the settings of the program |

## If it does not work

| Message or sign | Reason and remedy |
| --- | --- |
| `AI_NOT_INSTALLED` | The program has never been started on this PC. Start it once |
| `SETTINGS_DAMAGED` | The file is damaged, or MirrorHand cannot change this way of writing safely. The message names the file and the line. Repair it, or enter MirrorHand by hand |
| `SETTINGS_BUSY` | Another program has the file open or locked, it is write-protected or the disk is full. Close the program and try again |
| `NAME_TAKEN` | Another server has the name `mirrorhand`. Rename that one |
| `NO_CLIENT` | There is no program with this `id`. `clients()` lists them |
| Connected, but the tools are missing | Did the program start again? In Claude Code and Codex, `/mcp` shows the state. Claude Code can switch a server off there for a single project. Codex gives a server 10 s to start |
| Claude Desktop has lost the entry | People have reported that the app removes `mcpServers` when it starts or updates. Quit Claude, connect again, then start it |
| Claude Desktop ignores the entry | A company can switch local servers off (`isLocalDevMcpEnabled`) |
| VS Code does not start the server | It may ask first whether you trust it. Versions before 1.143 read other files |
