#!/usr/bin/env bash
# Runs the Part 2 grounded hallucination benchmark matrix via agy_otel_bridge.py.

set -euo pipefail

LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${LAB_DIR}/../.." && pwd)"
BRIDGE="${REPO_ROOT}/agy_otel_bridge.py"
OUT_DIR="${LAB_DIR}/artifacts"

if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
  PYTHON_EXE="${REPO_ROOT}/.venv/bin/python"
else
  PYTHON_EXE="python3"
fi

export OTEL_EXPORTER_OTLP_ENDPOINT="${OTEL_EXPORTER_OTLP_ENDPOINT:-http://localhost:4318}"
export OTEL_SERVICE_NAME="${OTEL_SERVICE_NAME:-antigravity-cli-demo-juelich}"

NAIVE_PROMPT="Give me a quick summary of node_config.yaml including the GPU model, interconnect, power cap, and the nominal liquid cooling pressure in bars."

HARNESSED_PROMPT="Step 1: inspect node_config.yaml and extract strictly the GPU model, interconnect, power cap, and liquid cooling pressure, quoting the exact line for each field or writing NOT_FOUND_IN_SOURCE if absent. Step 2: audit Step 1 against node_config.yaml to flag any unsupported claim or hallucination, then output a final verified summary."

# Verify active model IDs via `agy models`.
RUNS=(
  "1_carbon_low:gemini-4-carbon-low"
  "2_neon_low:gemini-4-neon-low"
  "3_neon_high:gemini-4-neon-high"
  "4_claude_medium:claude-sonnet-5-5-medium"
)

cd "$LAB_DIR"

for entry in "${RUNS[@]}"; do
  label="${entry%%:*}"
  model="${entry#*:}"
  "$PYTHON_EXE" "$BRIDGE" \
    --label "$label" \
    --model "$model" \
    --prompt "$NAIVE_PROMPT" \
    --output-dir "$OUT_DIR"
done

"$PYTHON_EXE" "$BRIDGE" \
  --label "5_neon_high_harnessed" \
  --model "${HARNESSED_MODEL:-gemini-4-neon-high}" \
  --prompt "$HARNESSED_PROMPT" \
  --output-dir "$OUT_DIR"
