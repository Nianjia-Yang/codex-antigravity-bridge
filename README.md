<p align="center">
  <img src="assets/logo.svg" alt="Codex Chat Logo" width="88" height="88" />
</p>

<h1 align="center">codex-desktop-mcp</h1>

<p align="center">
  Zero-dependency local MCP server &amp; Google Antigravity plugin for reading and messaging <strong>existing OpenAI Codex Desktop GUI threads</strong>.
</p>

<p align="center">
  <a href="README.zh-CN.md">简体中文</a>
</p>

---

## Why This Exists

Most Codex MCP bridges spawn a brand-new, headless `codex exec` subprocess that never appears in your Codex Desktop window.

**`codex-desktop-mcp`** connects directly to your **existing Codex Desktop projects and live GUI chats**:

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
git clone https://github.com/Nianjia-Yang/codex-desktop-mcp.git
cd codex-desktop-mcp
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
        "/absolute/path/to/codex-desktop-mcp/skills/codex-chat/mcp_server.py"
      ]
    }
  }
}
```

If your Codex data directory is in a non-default location, set the `CODEX_HOME` environment variable in the server entry.

## Architecture & Safety Notes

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
