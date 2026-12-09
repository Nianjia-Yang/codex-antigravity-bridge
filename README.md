<p align="center">
  <img src="assets/logo.svg" alt="Codex Chat Logo" width="88" height="88" />
</p>

<h1 align="center">codex-antigravity-bridge</h1>

<p align="center">
  Read and message existing chats in either direction between OpenAI Codex Desktop and Google Antigravity App.
</p>

<p align="center">
  <a href="README.zh-CN.md">简体中文</a>
</p>

---

## Why This Exists

Most Codex MCP bridges spawn a brand-new, headless `codex exec` subprocess that never appears in your Codex Desktop window.

| Start in | Use | Target |
|---|---|---|
| Antigravity or another stdio MCP client | `codex-chat` MCP tools | An existing local Codex Desktop chat |
| Codex Desktop | `antigravity-chat` skill | An existing local Antigravity App chat, including one in another project |

The `codex-chat` plugin connects to your existing Codex Desktop projects and chats:

- **Read-only local state inspection**: Queries `~/.codex/state_5.sqlite` (read-only mode) and `~/.codex/sessions/*.jsonl` to list registered projects, search chats by title, and read paginated thread history.
- **Live GUI thread handoff**: Queues follow-up messages straight into an existing Codex Desktop thread via `codex queue --thread <id> --message=... --resume`, so you can watch Codex reply inside the Codex Desktop UI and seamlessly take over at any time.
- **Zero external dependencies**: Pure Python 3.10+ standard library stdio JSON-RPC 2.0 MCP server (`mcp_server.py`).
- **Native Antigravity Plugin packaging**: Ships with `plugin.json`, `mcp_config.json`, `SKILL.md`, and `assets/logo.svg`, allowing one-time **"Always allow"** approval under Antigravity's **Tool Permissions → Plugin permissions** instead of repeated sandbox escape prompts.

## Exposed MCP Tools

| Tool | Read-only | Description |
| --- | :---: | --- |
| `codex_projects` | Yes | List registered local Codex Desktop projects and root paths (optional `search`). |
| `codex_list` | Yes | List or search chat threads in a project (`project` path or `project_name`). |
| `codex_read` | Yes | Read recent messages from a chat thread by exact title or ID (`limit`, `before` pagination). |
| `codex_send` | No | Queue a message into an existing Codex Desktop thread and return the CLI receipt/warnings. |

## Quick Start

### Prerequisites

- **Python 3.10+**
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

Then open a new Antigravity conversation (or restart the app):
1. Check **Customizations → Installed → Plugins** — **Codex Chat** will appear automatically.
2. The first time each tool runs (`codex_projects`, `codex_list`, `codex_read`, `codex_send`), click **Always allow** on the prompt. All granted tools are saved under **Settings → General → Tool Permissions → Plugin permissions**, eliminating future prompts across all conversations.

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

## Codex MCP implementation

- SQLite is always opened strictly read-only (`?mode=ro`) with a 5-second lock timeout so it never corrupts or blocks Codex Desktop's WAL database.
- Rollout `.jsonl` paths are validated to reside inside `~/.codex/sessions` or `~/.codex/archived_sessions` and match the target thread ID.
- `codex_send` runs `codex queue` with `stdin=DEVNULL` and captured `stdout`/`stderr`, preventing CLI output from corrupting the MCP stdio JSON-RPC stream while preserving receipts and wake warnings in the tool response.
- Every read/write call requires an explicit `project` path or `project_name` so a globally spawned MCP server can never accidentally target the wrong workspace.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
