<p align="center">
  <img src="assets/logo.svg" alt="Codex Chat Logo" width="88" height="88" />
</p>

<h1 align="center">codex-antigravity-bridge</h1>

<p align="center">
  Create chats, select models, read replies and send follow-ups between OpenAI Codex Desktop and Google Antigravity App in the background.
</p>

<p align="center">
  <a href="README.zh-CN.md">简体中文</a>
</p>

---

## Why This Exists

Most Codex MCP bridges spawn a brand-new, headless `codex exec` subprocess that never appears in your Codex Desktop window.

| Start in | Use | Target |
|---|---|---|
| Antigravity or another stdio MCP client | `codex-chat` MCP tools | Create a standalone or project chat in Codex Desktop, or contact an existing chat |
| Codex Desktop | `antigravity-chat` skill | Create an App chat in the sidecar's project, or contact an existing chat across projects |

The `codex-chat` plugin connects to your existing Codex Desktop projects and chats:

- **Read-only local state inspection**: Queries `~/.codex/state_5.sqlite` (read-only mode) and `~/.codex/sessions/*.jsonl` to list registered projects, search chats by title, and read paginated thread history.
- **Live GUI thread handoff**: Queues follow-up messages straight into an existing Codex Desktop thread via `codex queue --thread <id> --message=... --resume`, so you can watch Codex reply inside the Codex Desktop UI and seamlessly take over at any time.
- **Segmented history** uses the boundary saved by Codex to join the original log and the current segment. Earlier messages remain available when paging back, and discarded turns stay out of the results.
- **Desktop chat creation** uses the local Codex App Server to start a persistent chat and its first turn with optional model and reasoning effort.

## Exposed MCP Tools

| Tool | Read-only | Description |
| --- | :---: | --- |
| `codex_projects` | Yes | List registered local Codex Desktop projects and root paths (optional `search`). |
| `codex_list` | Yes | List or search chat threads in a project (`project` path or `project_name`). |
| `codex_read` | Yes | Read recent messages from a chat thread by exact title or ID (`limit`, `before` pagination). |
| `codex_send` | No | Queue a message into an existing Codex Desktop thread and return the CLI receipt/warnings. |
| `codex_create` | No | Create a chat with `title` and first `message`. Accepts one optional project selector, `model` and `effort`. |

## Quick Start

### Prerequisites

- **Python 3.10+** with the standard library for ordinary `.jsonl` logs. For compressed `.jsonl.zst` logs, use [Python 3.14+ with Zstandard support](https://docs.python.org/3.14/library/compression.zstd.html) or run `python -m pip install zstandard` with the interpreter that runs `codex-chat`.
- **OpenAI Codex Desktop** installed locally (primarily tested on Windows `OpenAI.Codex` AppX package; also falls back to `codex` on `PATH` on macOS/Linux)

### Option 1: Install as a Google Antigravity Plugin (Windows)

```powershell
git clone https://github.com/Nianjia-Yang/codex-antigravity-bridge.git
cd codex-antigravity-bridge
.\install.ps1
```

If Antigravity uses a different `PATH` than your terminal (for example, Anaconda or a custom Python install), pass `-PythonPath` explicitly:

```powershell
.\install.ps1 -PythonPath "D:\anaconda3\python.exe"
```

Find **Codex Chat** under **Customizations → Installed → Plugins**.

### Upgrade and verify segmented chat history

If `codex_list` finds a chat but `codex_read` reports “Chat rollout filename does not match the selected thread ID”, upgrade to **1.2.1 or later**. Some Codex logs end in `<thread-id>_<segment-id>.jsonl`. Use the chat ID returned by `codex_list` for both reading and sending. When the indexed `.jsonl` file is missing, the reader also checks for its exact `.jsonl.zst` counterpart.

From the repository's `main` branch, update the Antigravity plugin. Repeat any custom `-PythonPath` or `-PluginDir` arguments used during installation.

```powershell
git pull --ff-only
.\install.ps1
```

In Antigravity, select **Settings → MCP Servers → codex-chat → ⋮ → Restart**. To verify cross-project reading, call `codex_read` with the destination project's name and an exact chat title or ID. This example reads the latest ten messages.

```json
{"project_name":"Research","target":"Manuscript review","limit":10}
```

When `next_before` is a number, pass it as `before` in the next call. Check that the earlier page includes messages from before the split and that the latest page matches Codex Desktop.

### Create a Codex chat and grant project permission

In Antigravity, ask “Create a standalone Codex chat called Abstract review using gpt-6.2-astra with low reasoning effort. Ask it to wait for my abstract.” The `codex_create` arguments are

```json
{"title":"Abstract review","message":"Wait for my abstract.","model":"gpt-6.2-astra","effort":"low"}
```

To place the chat in a registered Codex project, add `"project_name":"Research"` or its absolute root as `project`. Omit both selectors for a standalone chat with its own working directory. Use its returned `cwd` as `project` and its `id` as `target` for `codex_read` or `codex_send`. Model and effort are validated against the account's model catalog. Queued follow-ups use the chat's existing settings.

Grant `codex_create` in the **Antigravity project making the call**. Read and send permissions are separate. If the App reports `user denied permission`, check that project's tool permissions. For manual configuration, append the following string to the existing `permissionGrants.permissionGrants.allow` array in `~/.gemini/config/projects/<project-id>.json`, preserving other settings. Restarting MCP refreshes the tool definition. Its permission comes from the project grant. [Antigravity permissions](https://antigravity.google/docs/permissions/)

```json
"mcp(codex-chat_codex-chat/codex_create)"
```

### Option 2: Use with Any Stdio MCP Client

Add the following to your client's MCP configuration (`mcp_config.json`, `claude_desktop_config.json`, etc.):

```json
{
  "mcpServers": {
    "codex-chat": {
      "command": "python",
      "args": [
        "-X",
        "utf8",
        "-u",
        "/absolute/path/to/codex-antigravity-bridge/skills/codex-chat/mcp_server.py"
      ]
    }
  }
}
```

If your Codex data directory is in a non-default location, set the `CODEX_HOME` environment variable in the server entry.

### From Codex to Antigravity App (Windows)

From the cloned repository, install both directions with `.\install.ps1 -IncludeAntigravityChat`. To install only the Codex skill and the Antigravity delivery sidecar, run:

```powershell
python -X utf8 install_antigravity_chat.py
```

For a custom App installation, pass `--language-server "C:\path\to\Antigravity\resources\bin\language_server.exe"` to the Python installer. It installs the skill under `$CODEX_HOME/skills` (default `~/.codex/skills`) and registers the `codex-chat-delivery` sidecar in `~/.gemini/config`. Both components use Python's standard library.

In Codex, ask: **“Use antigravity-chat to read the last three messages in the Antigravity project Research, chat Manuscript review.”** To send, specify the recipient and text. The skill reads saved App transcripts and sends via the App's background sidecar. Keep Antigravity running for delivery. A receipt records submission; reading the same chat confirms the message and any reply. To turn off delivery, disable the sidecar in Antigravity. [Google's sidecar documentation](https://antigravity.google/docs/sidecars/)

To create an Antigravity chat, ask Codex to “Start an Antigravity chat called Abstract review on Gemini 4 Hydrogen at its lowest thinking level. Ask it to wait for my abstract.” From the skill's directory, the equivalent is

```powershell
python -X utf8 scripts/chat.py create --title "Abstract review" --message "Wait for my abstract." --model gemini-4-hydrogen --effort low
python -X utf8 scripts/chat.py read "<returned chat ID>" --limit 2
```

Creation uses the project bound to `codex-chat-delivery`. Restart that sidecar in Antigravity if it reports an older worker after upgrading. For existing chats, `send` accepts the same model options across projects. The helper supports `low/medium/high/xhigh` for Gemini 4 Hydrogen and Neon, and `low/medium/high` for Carbon. Pass the full account-available variant ID for other models, including Claude. Antigravity can fall back to Flash when a requested variant is unavailable. Compare the receipt's `requested_model` with the assistant message's `model` field in `read`. If the receipt is uncertain, check the chat title or receipt ID before retrying. [Antigravity models and thinking levels](https://antigravity.google/docs/models/)

## Codex MCP implementation

- SQLite is always opened strictly read-only (`?mode=ro`) with a 5-second lock timeout so it never corrupts or blocks Codex Desktop's WAL database.
- The reader checks paths under `~/.codex/sessions` or `~/.codex/archived_sessions` and matches the selected thread ID. For segmented chats it validates both logs and follows the recorded history boundary to exclude discarded turns.
- `codex_send` runs `codex queue` with `stdin=DEVNULL` and captured `stdout`/`stderr`, preventing CLI output from corrupting the MCP stdio JSON-RPC stream while preserving receipts and wake warnings in the tool response.
- Listing, reading and queuing messages require an explicit `project` path or `project_name`. Creation accepts an optional project selector.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
