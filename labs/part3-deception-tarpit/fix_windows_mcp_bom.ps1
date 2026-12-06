<#
.SYNOPSIS
    Strips a leading UTF-8 BOM from Windows Antigravity CLI's mcp_config.json.
.DESCRIPTION
    Fixes Go JSON parser errors (`invalid character '\ufeff' looking for beginning of value`)
    when registering stdio MCP servers via `agy mcp add` on Windows.
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = "$HOME\.gemini\config\mcp_config.json"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ConfigPath)) {
    Write-Host "File not found ($ConfigPath). Creating clean UTF-8 (no BOM) empty config."
    New-Item -ItemType Directory -Path (Split-Path $ConfigPath -Parent) -Force | Out-Null
    [System.IO.File]::WriteAllText($ConfigPath, "{}", [System.Text.UTF8Encoding]::new($false))
    exit 0
}

Copy-Item $ConfigPath "$ConfigPath.bak" -Force
$raw = [System.IO.File]::ReadAllText($ConfigPath).TrimStart([char]0xFEFF)
if ([string]::IsNullOrWhiteSpace($raw)) {
    $raw = "{}"
}
[System.IO.File]::WriteAllText($ConfigPath, $raw, [System.Text.UTF8Encoding]::new($false))
Write-Host "Rewrote $ConfigPath without UTF-8 BOM (backup saved to $ConfigPath.bak)."
