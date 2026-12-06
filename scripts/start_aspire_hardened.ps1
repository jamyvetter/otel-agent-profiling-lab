<#
.SYNOPSIS
    Starts a local standalone .NET Aspire Dashboard with OTLP ApiKey authentication enabled.
.DESCRIPTION
    Implements the local telemetry hardening described in Part 2 Section 6:
    generates a high-entropy 128-bit OTLP API key, disables Aspire CLI telemetry,
    prints the matching Terminal 2 environment export, and launches Aspire Dashboard
    on OTLP/HTTP :4318 and Web UI :18888.
#>
[CmdletBinding()]
param(
    [string]$AspireVersion = "13.5.3",
    [string]$ApiKey = $env:ASPIRE_OTLP_API_KEY,
    [switch]$Unsecured
)

$ErrorActionPreference = "Stop"

$env:ASPIRE_CLI_TELEMETRY_OPTOUT = "1"
$env:ASPIRE_DASHBOARD_TELEMETRY_OPTOUT = "true"

if ($Unsecured) {
    Write-Warning "Starting Aspire Dashboard with UNSECURED OTLP endpoint (:4318). Use ApiKey mode for hardened labs."
    npx -y "@microsoft/aspire-cli@$AspireVersion" dashboard run
    exit $LASTEXITCODE
}

if ([string]::IsNullOrWhiteSpace($ApiKey)) {
    $ApiKey = [Convert]::ToHexString(
        [System.Security.Cryptography.RandomNumberGenerator]::GetBytes(16)
    )
}

Write-Host ""
Write-Host "=== Hardened .NET Aspire Dashboard (OTLP ApiKey Mode) ===" -ForegroundColor Cyan
Write-Host "Paste these lines in Terminal 2 before running Copilot CLI or agy_otel_bridge.py:" -ForegroundColor Yellow
Write-Host "  `$env:OTEL_EXPORTER_OTLP_ENDPOINT = `"http://localhost:4318`""
Write-Host "  `$env:OTEL_EXPORTER_OTLP_HEADERS  = `"x-otlp-api-key=$ApiKey`""
Write-Host ""

npx -y "@microsoft/aspire-cli@$AspireVersion" dashboard run `
    --Dashboard:Otlp:AuthMode=ApiKey `
    --Dashboard:Otlp:PrimaryApiKey="$ApiKey"
