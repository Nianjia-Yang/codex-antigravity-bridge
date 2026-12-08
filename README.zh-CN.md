<p align="center">
  <img src="assets/logo.svg" alt="Codex Chat Logo" width="88" height="88" />
</p>

<h1 align="center">codex-desktop-mcp</h1>

<p align="center">
  零外部依赖的本地 MCP Server 与 Google Antigravity 插件：直接读写并接力<strong>本机 OpenAI Codex 桌面版（GUI）已有的聊天线程</strong>。
</p>

<p align="center">
  <a href="README.md">English</a>
</p>

---

## 为什么做这个工具

大多数社区 `codex-mcp` 封装都是通过 `codex exec` 启动全新的无头命令行会话，你在 Codex 桌面端窗口里看不到上下文，也很难随时接管。

**`codex-desktop-mcp`** 直接对接本机 **Codex 桌面版里已有的项目与聊天**：

- **只读读取桌面端本地状态**：以只读模式查询 `~/.codex/state_5.sqlite` 和 `~/.codex/sessions/*.jsonl`，支持列出已登记项目、按标题搜索聊天以及向上翻页读取历史消息。
- **直接往桌面端现有对话入队续聊**：调用 Codex 桌面版自带的 `codex queue --thread <id> --message=... --resume`，把任务直接排进已有线程，桌面端实时可见完整回复，人机可随时接力。
- **纯 Python 标准库零依赖**：无需 `pip install`，即装即用，启动快、无 stdio 污染。
- **原生 Antigravity 插件封装**：内置 `plugin.json`、`mcp_config.json`、`SKILL.md` 和矢量图标，可直接进入 Antigravity 的 **Tool Permissions → Plugin permissions**，每个工具点一次 **Always allow** 后跨所有新对话免弹窗。

## 提供的 MCP 工具

| 工具名 | 只读 | 功能说明 |
| --- | :---: | --- |
| `codex_projects` | 是 | 列出本机 Codex 桌面版已登记的项目名称与根目录路径（支持 `search` 过滤）。 |
| `codex_list` | 是 | 列出或搜索指定项目的聊天列表（传 `project` 绝对路径或 `project_name`）。 |
| `codex_read` | 是 | 按完整标题或线程 ID 读取最近消息，支持 `limit` 与 `before` 翻页。 |
| `codex_send` | 否 | 向指定已有聊天发送消息并入队，返回回执（`receipt`）与唤醒警告（`warning`）。 |

## 快速安装

### 环境要求

- **Python 3.10+**
- 已安装本机 **OpenAI Codex Desktop**（主要在 Windows `OpenAI.Codex` 桌面版测试；macOS/Linux 会自动回退查找 `PATH` 中的 `codex`）

### 方式一：安装为 Google Antigravity 全局插件（Windows）

```powershell
git clone https://github.com/Nianjia-Yang/codex-desktop-mcp.git
cd codex-desktop-mcp
.\install.ps1
```

如果使用 Anaconda 或自定义 Python 环境，建议显式传入解释器绝对路径：

```powershell
.\install.ps1 -PythonPath "D:\anaconda3\python.exe"
```

安装完成后重开一个新对话（或重启 Antigravity）：
1. 在 **Customizations → Installed → Plugins** 中即可看到 **Codex Chat** 插件。
2. 4 个工具首次调用时各自点一次 **Always allow（始终允许）**，权限会自动记录在 **Settings → General → Tool Permissions → Plugin permissions**，之后跨所有新对话不再弹确认框。

### 方式二：接入任意支持 Stdio 的 MCP 客户端

在客户端配置（如 `mcp_config.json`、`claude_desktop_config.json`）中添加：

```json
{
  "mcpServers": {
    "codex-chat": {
      "command": "python",
      "args": [
        "-X",
        "utf8",
        "-u",
        "/path/to/codex-desktop-mcp/skills/codex-chat/mcp_server.py"
      ]
    }
  }
}
```

如果你的 Codex 数据目录不在默认 `~/.codex`，可在配置中通过 `env.CODEX_HOME` 指定。

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 开源协议

[MIT](LICENSE)
