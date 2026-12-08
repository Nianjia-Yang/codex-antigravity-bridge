<#
.SYNOPSIS
Install codex-desktop-mcp as a global Google Antigravity plugin.

.PARAMETER PythonPath
Optional absolute path to python.exe. Defaults to auto-detecting python on PATH.

.PARAMETER PluginDir
Optional installation path. Defaults to ~/.gemini/config/plugins/codex-chat.
#>
[CmdletBinding()]
param(
    [string]$PythonPath = "",
    [string]$PluginDir = (Join-Path $env:USERPROFILE ".gemini\config\plugins\codex-chat")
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

$ServerScript = Join-Path $PluginDir "skills\codex-chat\mcp_server.py"
$McpConfig = @{
    mcpServers = @{
        "codex-chat" = @{
            command = $PythonPath
            args = @("-X", "utf8", "-u", $ServerScript)
        }
    }
} | ConvertTo-Json -Depth 5

[System.IO.File]::WriteAllText(
    (Join-Path $PluginDir "mcp_config.json"),
    $McpConfig + "`n",
    [System.Text.UTF8Encoding]::new($false)
)

Write-Host "Installed Codex Chat plugin to: $PluginDir"
Write-Host "Python executable: $PythonPath"
Write-Host "Next: restart or open a new Antigravity conversation, and click 'Always allow' once per tool."
