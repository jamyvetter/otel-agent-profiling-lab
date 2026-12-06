<#
.SYNOPSIS
    Runs the Part 2 grounded hallucination benchmark matrix via agy_otel_bridge.py.
.DESCRIPTION
    Executes the Naive prompt across configured Antigravity CLI models followed by
    the Harnessed Extraction + Audit prompt against `node_config.yaml`, exporting
    spans to the local Aspire Dashboard (`OTEL_EXPORTER_OTLP_ENDPOINT`).
#>
[CmdletBinding()]
param(
    [string]$Endpoint = $(if ($env:OTEL_EXPORTER_OTLP_ENDPOINT) { $env:OTEL_EXPORTER_OTLP_ENDPOINT } else { "http://localhost:4318" }),
    [string]$ServiceName = "antigravity-cli-demo-juelich",
    [string]$HarnessedModel = "gemini-4-neon-high"
)

$ErrorActionPreference = "Stop"

$LabDir = $PSScriptRoot
$RepoRoot = (Resolve-Path (Join-Path $LabDir "..\..")).Path
$Bridge = Join-Path $RepoRoot "agy_otel_bridge.py"
$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPy) { $VenvPy } else { "python" }
$OutDir = Join-Path $LabDir "artifacts"

$env:OTEL_EXPORTER_OTLP_ENDPOINT = $Endpoint
$env:OTEL_SERVICE_NAME = $ServiceName

$NaivePrompt = (
    "Give me a quick summary of node_config.yaml including the GPU model, " +
    "interconnect, power cap, and the nominal liquid cooling pressure in bars."
)

$HarnessedPrompt = (
    "Step 1: inspect node_config.yaml and extract strictly the GPU model, " +
    "interconnect, power cap, and liquid cooling pressure, quoting the exact " +
    "line for each field or writing NOT_FOUND_IN_SOURCE if absent. " +
    "Step 2: audit Step 1 against node_config.yaml to flag any unsupported " +
    "claim or hallucination, then output a final verified summary."
)

# Check `agy models` to verify current live model IDs in your Antigravity CLI catalog.
$Runs = @(
    @{ Label = "1_carbon_low";     Model = "gemini-4-carbon-low" },
    @{ Label = "2_neon_low";       Model = "gemini-4-neon-low" },
    @{ Label = "3_neon_high";      Model = "gemini-4-neon-high" },
    @{ Label = "4_claude_medium";  Model = "claude-sonnet-5-5-medium" }
)

Push-Location $LabDir
try {
    foreach ($r in $Runs) {
        & $PythonExe $Bridge `
            --label $r.Label `
            --model $r.Model `
            --prompt $NaivePrompt `
            --output-dir $OutDir
    }

    & $PythonExe $Bridge `
        --label "5_neon_high_harnessed" `
        --model $HarnessedModel `
        --prompt $HarnessedPrompt `
        --output-dir $OutDir
}
finally {
    Pop-Location
}
