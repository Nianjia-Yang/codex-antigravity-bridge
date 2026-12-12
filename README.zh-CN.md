<p align="center">
  <img src="assets/logo.svg" alt="Codex Chat Logo" width="88" height="88" />
</p>

<h1 align="center">codex-antigravity-bridge</h1>

<p align="center">
  在 OpenAI Codex 桌面版和 Google Antigravity App 之间后台新建聊天、指定模型、读取对话和发送消息。
</p>

<p align="center">
  <a href="README.md">English</a>
</p>

---

## 为什么做这个工具

大多数社区 `codex-mcp` 封装都是通过 `codex exec` 启动全新的无头命令行会话，你在 Codex 桌面端窗口里看不到上下文，也很难随时接管。

| 从哪里发起 | 使用的工具 | 可以联系的对话 |
|---|---|---|
| Antigravity 或其他 stdio MCP 客户端 | `codex-chat` MCP 工具 | 新建 Codex 项目聊天或独立聊天，读取或联系已有聊天 |
| Codex 桌面版 | `antigravity-chat` 技能 | 在 sidecar 绑定项目新建 App 聊天，跨项目读取或联系已有聊天 |

`codex-chat` 通过本机 Codex App Server 创建桌面聊天并启动首轮，可指定模型和思考强度。

- **只读读取桌面端本地状态**：以只读模式查询 `~/.codex/state_5.sqlite` 和 `~/.codex/sessions/*.jsonl`，支持列出已登记项目、按标题搜索聊天以及向上翻页读取历史消息。
- **直接往桌面端现有对话入队续聊**：调用 Codex 桌面版自带的 `codex queue --thread <id> --message=... --resume`，把任务直接排进已有线程，桌面端实时可见完整回复，人机可随时接力。
- **分段聊天记录**。按 Codex 保存的分界点合并原始记录和当前分段，向前翻页可读到分段前的消息，已撤销的内容会被排除。
- **权限按工具配置**。可只在需要操作 Codex 的反重力项目中允许新建聊天。

## 提供的 MCP 工具

| 工具名 | 只读 | 功能说明 |
| --- | :---: | --- |
| `codex_projects` | 是 | 列出本机 Codex 桌面版已登记的项目名称与根目录路径（支持 `search` 过滤）。 |
| `codex_list` | 是 | 列出或搜索指定项目的聊天列表（传 `project` 绝对路径或 `project_name`）。 |
| `codex_read` | 是 | 按完整标题或线程 ID 读取最近消息，支持 `limit` 与 `before` 翻页。 |
| `codex_send` | 否 | 向指定已有聊天发送消息并入队，返回回执（`receipt`）与唤醒警告（`warning`）。 |
| `codex_create` | 否 | 用 `title` 和首条 `message` 新建聊天。可选 `project` 或 `project_name`，以及 `model`、`effort`。 |

## 快速安装

### 环境要求

- **Python 3.10+**。普通 `.jsonl` 记录只需标准库。读取 `.jsonl.zst` 压缩记录时，可使用[支持 Zstandard 的 Python 3.14 及以上版本](https://docs.python.org/3.14/library/compression.zstd.html)，或用运行 `codex-chat` 的解释器执行 `python -m pip install zstandard`。
- 已安装本机 **OpenAI Codex Desktop**（主要在 Windows `OpenAI.Codex` 桌面版测试；macOS/Linux 会自动回退查找 `PATH` 中的 `codex`）

### 方式一：安装为 Google Antigravity 全局插件（Windows）

```powershell
git clone https://github.com/Nianjia-Yang/codex-antigravity-bridge.git
cd codex-antigravity-bridge
.\install.ps1
```

如果使用 Anaconda 或自定义 Python 环境，建议显式传入解释器绝对路径：

```powershell
.\install.ps1 -PythonPath "D:\anaconda3\python.exe"
```

在 **Customizations → Installed → Plugins** 中查看 **Codex Chat**。

### 升级并验证分段聊天读取

如果 `codex_list` 能找到聊天，但 `codex_read` 报“聊天文件名与所选聊天 ID 不匹配”，请升级到 **1.2.1 或更高版本**。部分 Codex 记录的文件名以 `<聊天 ID>_<分段 ID>.jsonl` 结尾。读取和续聊都使用 `codex_list` 返回的聊天 ID。如果索引中的 `.jsonl` 文件已经移除，插件会再检查同一目录下的同名 `.jsonl.zst` 压缩文件。

在已克隆仓库的 `main` 分支运行以下命令，更新反重力插件。首次安装时如果指定过 `-PythonPath` 或 `-PluginDir`，升级时沿用相同参数。

```powershell
git pull --ff-only
.\install.ps1
```

在反重力中打开 **Settings → MCP Servers → codex-chat → ⋮ → Restart**，重启服务。跨项目读取时，给 `codex_read` 传入目标项目名和完整聊天标题或 ID。例如，读取“研究”项目中《论文审阅》的最近 10 条消息可用以下参数。

```json
{"project_name":"研究","target":"论文审阅","limit":10}
```

如果返回的 `next_before` 是数字，下次调用时把它作为 `before` 传入。向前翻页核对分段前的消息，再对照 Codex 桌面版确认最新回复。

### 新建 Codex 聊天和配置权限

在反重力里说“在 Codex 新建独立聊天《摘要审阅》，用 gpt-6.2-astra、低思考强度，首条消息发‘请等我提供摘要’”。对应的 `codex_create` 参数为

```json
{"title":"摘要审阅","message":"请等我提供摘要","model":"gpt-6.2-astra","effort":"low"}
```

要归入已登记的 Codex 项目，再加 `"project_name":"论文"` 或用 `project` 指定根目录。省略这两项时，新聊天有独立工作目录；用返回的 `cwd` 作为 `project`，再按返回的 `id` 调用 `codex_read` 或 `codex_send`。模型和强度按当前账号的模型目录校验。后续通过 `codex_send` 入队时沿用原聊天设置。

在**发起调用的反重力项目**中，按需允许 `codex_create`。已有的读取和发送授权分别生效。若提示 `user denied permission`，检查该项目的工具权限。手动配置时，在 `~/.gemini/config/projects/<项目ID>.json` 已有的 `permissionGrants.permissionGrants.allow` 数组中添加下列字符串，并保留其他项目设置。重启 MCP 可以刷新工具定义，执行权限由项目授权决定。[反重力权限文档](https://antigravity.google/docs/permissions/)

```json
"mcp(codex-chat_codex-chat/codex_create)"
```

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
        "/path/to/codex-antigravity-bridge/skills/codex-chat/mcp_server.py"
      ]
    }
  }
}
```

如果你的 Codex 数据目录不在默认 `~/.codex`，可在配置中通过 `env.CODEX_HOME` 指定。

### 从 Codex 联系反重力 App（Windows）

在克隆好的仓库中运行 `.\install.ps1 -IncludeAntigravityChat` 可安装两个方向的工具。如果只需要 Codex 侧的技能和反重力后台投递程序，运行：

```powershell
python -X utf8 install_antigravity_chat.py
```

如果反重力装在自定义目录，给 Python 安装命令加上 `--language-server "C:\path\to\Antigravity\resources\bin\language_server.exe"`。技能安装到 `$CODEX_HOME/skills`，默认是 `~/.codex/skills`。安装器还会在 `~/.gemini/config` 注册名为 `codex-chat-delivery` 的 sidecar。两者均使用 Python 标准库。

在 Codex 里可以直接说：“用 antigravity-chat 读取反重力『研究』项目里《论文审阅》的最近三条消息。”要发送时，指定项目、聊天和正文。读取使用本机已保存的 App 对话记录。发送时保持反重力运行，sidecar 会在后台投递，不占用前台。回执表示接口已接收，再读原聊天可核对送达和答复。需要关闭投递时，在反重力里停用该 sidecar。[Google 官方 sidecar 说明](https://antigravity.google/docs/sidecars/)

也可以说“在反重力新建《摘要审阅》，选 Gemini 4 Hydrogen 最低档，发‘请等我提供摘要’”。技能目录中的等价命令为

```powershell
python -X utf8 scripts/chat.py create --title "摘要审阅" --message "请等我提供摘要" --model gemini-4-hydrogen --effort low
python -X utf8 scripts/chat.py read "<返回的聊天 ID>" --limit 2
```

新聊天归入 `codex-chat-delivery` 在反重力中绑定的项目。升级后如提示 sidecar 版本过旧，在反重力里重启该 sidecar。已有聊天可跨项目指定 ID，`send` 同样支持 `--model` 和 `--effort`。Gemini 4 Hydrogen 和 Neon 支持 `low/medium/high/xhigh`，Carbon 支持 `low/medium/high`。Claude 等模型可传账号可用的完整变体 ID。反重力可能将不可用的型号回退到 Flash。回执的 `requested_model` 是请求值，读回助手消息里的 `model` 才能核对实际型号或档位。如果回执状态不确定，先按标题或回执 ID 核对，避免重复投递。[Google 模型与思考档位](https://antigravity.google/docs/models/)

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 开源协议

[MIT](LICENSE)
