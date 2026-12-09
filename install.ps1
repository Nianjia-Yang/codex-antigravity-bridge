<#
.SYNOPSIS
Install the Codex Chat plugin for Google Antigravity.

.PARAMETER PythonPath
Optional absolute path to python.exe. Defaults to auto-detecting python on PATH.

.PARAMETER PluginDir
Optional installation path. Defaults to ~/.gemini/config/plugins/codex-chat.

.PARAMETER IncludeAntigravityChat
Also install the antigravity-chat skill for Codex and enable background delivery.
#>
[CmdletBinding()]
param(
    [string]$PythonPath = "",
    [string]$PluginDir = (Join-Path $env:USERPROFILE ".gemini\config\plugins\codex-chat"),
    [switch]$IncludeAntigravityChat
)

$ErrorActionPreference = "Stop"

if (-not $PythonPath) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) {
        $cmd = Get-Command python3 -ErrorAction SilentlyContinue
    }
    if (-not $cmd) {
        throw "Could not locate python on PATH. Re-run with -PythonPath 'C:\path\to\python.exe'."
    }
    $PythonPath = $cmd.Source
}

if (-not (Test-Path -LiteralPath $PythonPath)) {
    throw "Python executable not found: $PythonPath"
}

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

New-Item -ItemType Directory -Force -Path $PluginDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $PluginDir "assets") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $PluginDir "skills\codex-chat") | Out-Null

Copy-Item -LiteralPath (Join-Path $RepoRoot "plugin.json") -Destination (Join-Path $PluginDir "plugin.json") -Force
Copy-Item -LiteralPath (Join-Path $RepoRoot "assets\logo.svg") -Destination (Join-Path $PluginDir "assets\logo.svg") -Force
Copy-Item -LiteralPath (Join-Path $RepoRoot "skills\codex-chat\SKILL.md") -Destination (Join-Path $PluginDir "skills\codex-chat\SKILL.md") -Force
Copy-Item -LiteralPath (Join-Path $RepoRoot "skills\codex-chat\history.py") -Destination (Join-Path $PluginDir "skills\codex-chat\history.py") -Force
Copy-Item -LiteralPath (Join-Path $RepoRoot "skills\codex-chat\mcp_server.py") -Destination (Join-Path $PluginDir "skills\codex-chat\mcp_server.py") -Force
Copy-Item -LiteralPath (Join-Path $RepoRoot "skills\codex-chat\create_chat.py") -Destination (Join-Path $PluginDir "skills\codex-chat\create_chat.py") -Force

$ServerScript = Join-Path $PluginDir "skills\codex-chat\mcp_server.py"
$McpConfig = @{
    mcpServers = @{
        "codex-chat" = @{
            command = $PythonPath
            args = @("-B", "-X", "utf8", "-u", $ServerScript)
            tools = @{ codex_create = @{ eager = $true } }
        }
    }
} | ConvertTo-Json -Depth 8

[System.IO.File]::WriteAllText(
    (Join-Path $PluginDir "mcp_config.json"),
    $McpConfig + "`n",
    [System.Text.UTF8Encoding]::new($false)
)

Write-Host "Installed Codex Chat plugin to: $PluginDir"
if ($IncludeAntigravityChat) {
    & $PythonPath -X utf8 (Join-Path $RepoRoot "install_antigravity_chat.py")
    if ($LASTEXITCODE -ne 0) { throw "antigravity-chat installation failed." }
}
Write-Host "Python executable: $PythonPath"
Write-Host "In Antigravity, restart the codex-chat MCP server and configure the tools you need in the calling project's permissions."
