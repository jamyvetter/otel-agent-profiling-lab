#!/usr/bin/env bash
# Starts a local standalone .NET Aspire Dashboard with 128-bit OTLP ApiKey auth.
# Pass `--unsecured` to fall back to Part 1's unauthenticated loopback mode.

set -euo pipefail

ASPIRE_VERSION="${ASPIRE_VERSION:-13.5.3}"
UNSECURED=false

if [[ "${1:-}" == "--unsecured" ]]; then
  UNSECURED=true
fi

export ASPIRE_CLI_TELEMETRY_OPTOUT="1"
export ASPIRE_DASHBOARD_TELEMETRY_OPTOUT="true"

if [[ "$UNSECURED" == "true" ]]; then
  echo "[WARN] Starting Aspire Dashboard with UNSECURED OTLP endpoint (:4318)." >&2
  exec npx -y "@microsoft/aspire-cli@${ASPIRE_VERSION}" dashboard run
fi

API_KEY="${ASPIRE_OTLP_API_KEY:-}"
if [[ -z "$API_KEY" ]]; then
  API_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(16).upper())')"
fi

cat <<EOF

=== Hardened .NET Aspire Dashboard (OTLP ApiKey Mode) ===
Run these exports in Terminal 2 before launching Copilot CLI or agy_otel_bridge.py:
  export OTEL_EXPORTER_OTLP_ENDPOINT="http://localhost:4318"
  export OTEL_EXPORTER_OTLP_HEADERS="x-otlp-api-key=${API_KEY}"

EOF

exec npx -y "@microsoft/aspire-cli@${ASPIRE_VERSION}" dashboard run \
  --Dashboard:Otlp:AuthMode=ApiKey \
  --Dashboard:Otlp:PrimaryApiKey="${API_KEY}"
