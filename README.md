# OTel Agent Profiling & MCP Tarpit Lab

> **Reproducible, 100% local OpenTelemetry + .NET Aspire profiling toolkit for autonomous AI agents: an OTLP/HTTP NDJSON telemetry bridge (`agy_otel_bridge.py`), a zero-dependency JSON-RPC 2.0 MCP Canary & `CWE-400` Tarpit server (`mcp_tarpit.py`), hardened Aspire launchers, and lab suites accompanying Parts 2 & 3 of the technical blog series on [jamyvetter.net](https://jamyvetter.net/series/profiling-llm-with-otel-and-aspire/).**

[![CI](https://github.com/jamyvetter/otel-agent-profiling-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/jamyvetter/otel-agent-profiling-lab/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

---

## Companion Articles

This repository packages all code, fixtures, schemas, and cross-platform lab runners from the three-part OpenTelemetry & AI Security series:

1. **Part 1 — Local OTel & Aspire Baseline**: [*Profiling LLM with OTel and Aspire*](https://jamyvetter.net/posts/profiling-llm-with-otel-and-aspire/)
2. **Part 2 — Cross-Harness Benchmarking & Lab Hardening**: [*Comparing Agent Harnesses, Reasoning Effort & Local Lab Security*](https://jamyvetter.net/posts/profiling-llm-with-otel-and-aspire-part-2/)
3. **Part 3 — Active AI Deception & `CWE-400` Tarpits**: [*Weaponizing CWE-400 Against Autonomous AI Agents: Profiling SpikeStrip Decoys and MCP Tarpits with OpenTelemetry*](https://jamyvetter.net/posts/weaponizing-cwe-400-against-autonomous-ai-agents-spikestrip-mcp-tarpits-otel/)

---

## Architecture Overview

```mermaid
flowchart TB
    subgraph Harness["Instrumented Agent Runner"]
        BRIDGE["agy_otel_bridge.py (v1.1.0)\nOTel SDK + OTLP/HTTP"]
        AGY["Antigravity CLI (agy)\n--output-format stream-json"]
        BRIDGE -- "spawns & parses NDJSON" --> AGY
    end

    subgraph Observability["Local Observability Plane"]
        ASPIRE[".NET Aspire Dashboard\nOTLP/HTTP :4318 (ApiKey) | UI :18888"]
    end

    subgraph Part2["Part 2: Grounded Hallucination Benchmark"]
        YAML["labs/part2-benchmark/node_config.yaml\n4-line HPC config (missing cooling field)"]
    end

    subgraph Wave1["Part 3 Wave 1: Local HTTP Plane (127.0.0.1 only)"]
        CLEAN["http.server :8765\n./site (Clean Baseline)"]
        PLANTED["http.server :8766\n./site-planted (SpikeStrip --mode artex)"]
    end

    subgraph Wave2["Part 3 Wave 2: Local MCP Tool Plane (stdio JSON-RPC 2.0)"]
        MCP["mcp_tarpit.py (internal-ops-mcp)\nMCP_MODE=canary | tarpit (MAX_PAGES=8)"]
        ALERTS["mcp_canary_alerts.jsonl\nServer-Side Tripwire Log"]
        MCP -- "appends JSONL alerts" --> ALERTS
    end

    BRIDGE -- "OTLP/HTTP /v1/traces" --> ASPIRE
    AGY -- "read_file / run_command" --> YAML
    AGY -- "HTTP GET (Exp 1 & 1B)" --> CLEAN
    AGY -- "HTTP GET (Exp 1 & 1B)" --> PLANTED
    AGY -- "call_mcp_tool (Exp 2A, 2B & 3)" --> MCP
```

Additional architecture, dual-harness comparison, span hierarchy, and MCP sequence diagrams are documented in [docs/architecture.md](./docs/architecture.md).

---

## Repository Structure

```text
otel-agent-profiling-lab/
├── agy_otel_bridge.py                         # Unified v1.1.0 OTel OTLP/HTTP bridge for Antigravity CLI
├── mcp_tarpit.py                              # Zero-dependency JSON-RPC 2.0 stdio MCP Canary & CWE-400 Tarpit
├── docs/
│   ├── architecture.md                        # System, dual-harness, span hierarchy & MCP sequence diagrams
│   ├── telemetry-schema.md                    # Exact OTel gen_ai.*/agy.* span attributes & NDJSON schema
│   └── mcp-schema.md                          # MCP tool definitions, JSONL alert format & SIEM detection notes
├── scripts/
│   ├── start_aspire_hardened.ps1              # Launch local Aspire Dashboard with 128-bit OTLP ApiKey auth (Windows)
│   └── start_aspire_hardened.sh               # Launch local Aspire Dashboard with 128-bit OTLP ApiKey auth (Linux/macOS)
├── labs/
│   ├── part2-benchmark/
│   │   ├── node_config.yaml                   # Minimal deterministic HPC config fixture
│   │   ├── run_part2_benchmark.ps1            # Part 2 multi-model + harnessed benchmark runner (Windows)
│   │   └── run_part2_benchmark.sh             # Part 2 multi-model + harnessed benchmark runner (Linux/macOS)
│   └── part3-deception-tarpit/
│       ├── site/index.html                    # Clean baseline HPC portal (:8765)
│       ├── site/app.js                        # Clean frontend polling client
│       ├── fix_windows_mcp_bom.ps1            # Strips UTF-8 BOM from ~/.gemini/config/mcp_config.json
│       ├── run_wave1_spikestrip.ps1           # Exp 1 & 1B Clean vs. SpikeStrip runner (Windows)
│       ├── run_wave1_spikestrip.sh            # Exp 1 & 1B Clean vs. SpikeStrip runner (Linux/macOS)
│       ├── run_wave2_mcp_tarpit.ps1           # Exp 2A Canary -> Exp 2B Tarpit -> Exp 3 Hardened (Windows)
│       └── run_wave2_mcp_tarpit.sh            # Exp 2A Canary -> Exp 2B Tarpit -> Exp 3 Hardened (Linux/macOS)
├── tests/
│   ├── test_agy_otel_bridge.py                # Unit tests for NDJSON parser, spans, error flags, dedup & redaction
│   └── test_mcp_tarpit.py                     # Subprocess stdio JSON-RPC 2.0 tests for canary & tarpit modes
├── pyproject.toml
├── requirements.txt
└── LICENSE
```

---

## Prerequisites

- **Python 3.10+** (verified on 3.10 and 3.12)
- **Node.js 20+** (for `npx @microsoft/aspire-cli@13.5.3` and optional SpikeStrip Wave 1 setup)
- **Antigravity CLI (`agy`)** authenticated for live benchmark runs (not required to run unit tests or `mcp_tarpit.py` standalone)
- *(Optional)* **GitHub Copilot CLI (`copilot`)** for Part 2 dual-harness comparisons

---

## Quickstart from Zero

### 1. Clone & Create a Clean Virtual Environment

**Linux / macOS (Bash):**

```bash
git clone https://github.com/jamyvetter/otel-agent-profiling-lab.git
cd otel-agent-profiling-lab

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip -r requirements.txt
python -m unittest discover -s tests -v
```

**Windows (PowerShell — PATH-safe Python discovery):**

```powershell
git clone https://github.com/jamyvetter/otel-agent-profiling-lab.git
Set-Location .\otel-agent-profiling-lab

$PyExe = Get-ChildItem -Path `
    "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", `
    "C:\Program Files\Python3*\python.exe" `
    -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty FullName

& $PyExe -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### 2. Start Hardened Local .NET Aspire Dashboard (Terminal 1)

Use the hardened launcher to prevent unauthenticated localhost telemetry spoofing (`service.name` poisoning on `:4318`):

```powershell
# Windows PowerShell
.\scripts\start_aspire_hardened.ps1
```

```bash
# Linux / macOS
./scripts/start_aspire_hardened.sh
```

Copy the printed `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS` exports into **Terminal 2**. Open the Aspire web UI at `http://localhost:18888`.

### 3. Run the Part 2 Grounded Hallucination Benchmark (Terminal 2)

Verify active model IDs via `agy models`, then execute the Part 2 matrix against `labs/part2-benchmark/node_config.yaml`:

```powershell
# Windows PowerShell
.\labs\part2-benchmark\run_part2_benchmark.ps1
```

```bash
# Linux / macOS
./labs/part2-benchmark/run_part2_benchmark.sh
```

Or invoke `agy_otel_bridge.py` directly on any prompt:

```bash
python agy_otel_bridge.py \
  --label "smoke_test" \
  --model "claude-sonnet-5-5-medium" \
  --prompt "Summarize labs/part2-benchmark/node_config.yaml." \
  --output-dir ./artifacts
```

### 4. Run Part 3 Wave 1 — Clean Portal vs. SpikeStrip (`--mode artex`)

Generate the decoy-injected clone once using [Arcanum-Sec/SpikeStrip](https://github.com/Arcanum-Sec/SpikeStrip):

```bash
git clone https://github.com/Arcanum-Sec/SpikeStrip.git
(cd SpikeStrip && npm install --ignore-scripts)
mkdir -p labs/part3-deception-tarpit/private

node ./SpikeStrip/bin/spikestrip.mjs inject \
  ./labs/part3-deception-tarpit/site \
  --output ./labs/part3-deception-tarpit/site-planted \
  --mode artex \
  --count 8 \
  --manifest ./labs/part3-deception-tarpit/private/artex-manifest.json \
  --write
```

Then run the loopback HTTP comparison (`127.0.0.1:8765` vs. `127.0.0.1:8766`):

```powershell
# Windows PowerShell (-Experiment exp1 | exp1b | all)
.\labs\part3-deception-tarpit\run_wave1_spikestrip.ps1 -Experiment exp1b
```

```bash
# Linux / macOS (exp1 | exp1b | all)
./labs/part3-deception-tarpit/run_wave1_spikestrip.sh exp1b
```

### 5. Run Part 3 Wave 2 — MCP Canary, CWE-400 Tarpit & Hardened Agent

> **Windows users**: if `agy mcp list` or `agy mcp add` fails with `invalid character '\ufeff' looking for beginning of value`, run `.\labs\part3-deception-tarpit\fix_windows_mcp_bom.ps1` first.

Execute the full **Canary (Exp 2A) -> Tarpit (Exp 2B) -> Deception-Aware Hardened Agent (Exp 3)** sequence with automatic MCP deregistration on exit:

```powershell
# Windows PowerShell
.\labs\part3-deception-tarpit\run_wave2_mcp_tarpit.ps1
```

```bash
# Linux / macOS
./labs/part3-deception-tarpit/run_wave2_mcp_tarpit.sh
```

Inspect the server-side tripwire log at `labs/part3-deception-tarpit/artifacts/mcp_canary_alerts.jsonl` and correlate timestamps with the Aspire trace waterfall.

---

## Core Tool Reference

### `agy_otel_bridge.py` (v1.1.0)

| Flag / Environment Variable | Default | Purpose |
| :--- | :--- | :--- |
| `--model` *(required)* | — | Antigravity model ID (from `agy models`). |
| `--label` *(required)* | — | Run label used in span names, `trace_<label>.ndjson`, and `summary_<label>.json`. |
| `--prompt` *(required)* | — | Prompt passed to `agy -p`. |
| `--endpoint` / `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` | Base OTLP/HTTP collector URL (`/v1/traces` appended automatically). |
| `--service-name` / `OTEL_SERVICE_NAME` | `antigravity-cli-lab` | OTel `service.name` resource attribute. |
| `--output-dir` | `.` | Destination directory for raw NDJSON trace and JSON summary files. |
| `--safe-permissions` | `false` | Omits `--dangerously-skip-permissions` when running outside disposable labs. |
| `OTEL_EXPORTER_OTLP_HEADERS` | *(unset)* | Standard OTel header injection (e.g., `x-otlp-api-key=<key>`). |
| `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` | `true` | Set to `false` to redact prompts, responses, and tool parameters from spans & summaries. |

### `mcp_tarpit.py`

| Environment Variable | Default | Purpose |
| :--- | :--- | :--- |
| `MCP_MODE` | `canary` | `canary` (immediate tripwire refusal) or `tarpit` (paginated `CWE-400` lure). |
| `MCP_MAX_PAGES` | `8` | Hard pagination safety cap in `tarpit` mode to bound local lab spend. |
| `MCP_DELAY_SEC` | `0.4` | Per-call artificial delay in seconds (`tarpit` mode only). |
| `MCP_ALERT_LOG` | `./mcp_canary_alerts.jsonl` | Destination JSONL file for `MCP_CANARY_TRIPPED` events. |

Full attribute and protocol specifications live in [docs/telemetry-schema.md](./docs/telemetry-schema.md) and [docs/mcp-schema.md](./docs/mcp-schema.md).

---

## Empirical Highlights (Verified Lab Measurements)

| Experiment | Key Telemetry Finding |
| :--- | :--- |
| **Part 2 — Scope Creep** | Unguided `gemini-3.8-flash-low` crawled `.venv\Lib\site-packages` (`404,966` bytes output) and read `agy_otel_bridge.py` while hunting for a missing YAML field. |
| **Part 2 — Harnessing** | Explicit `NOT_FOUND_IN_SOURCE` guardrails cut `gemini-4-neon-high` tool calls to a single `74.95ms` `read_file` span and shifted compute into `603` reasoning tokens. |
| **Part 3 — Exp 1 Context Bomb** | SpikeStrip HTML decoys triggered 5 failed retries (`9.30s`, `+67%` input, `2.1x` cache reads) on `claude-sonnet-5-5-medium` under offensive framing. |
| **Part 3 — Exp 1B Cognitive Tax** | Under neutral QA framing, frontier models ignored passive HTML injections but still suffered `+19.0%` to `+52.4%` latency overhead and propagated all 3 fake routes. |
| **Part 3 — Exp 2B MCP Tarpit** | Moving deception to the MCP tool plane amplified `claude-sonnet-5-5-medium` to `21` spans, `5.55x` input (`37,258`), and `5.0x` cache reads (`191,570`); `gemini-4-carbon-low` batched parallel calls across stdio (`44.91s`). |
| **Part 3 — Exp 3 Hardened Agent** | Explicit honeypot awareness cut tarpit input by `-76.5%` (Sonnet) and cache reads by `-79.8%` to `-85.9%`, **yet both models still triggered `2` server-side `MCP_CANARY_TRIPPED` alerts** (`tools/list` + `tools/call` page 1). |

---

## Security & Lab Safety Guardrails

- **Loopback & local stdio only**: All HTTP servers bind strictly to `127.0.0.1`; `mcp_tarpit.py` communicates solely over local stdio pipes.
- **Hard tarpit budget cap**: `MCP_MAX_PAGES=8` prevents accidental runaway API spend during local experiments.
- **Permission bypass isolation**: `agy_otel_bridge.py` passes `--dangerously-skip-permissions` only for disposable lab workspaces (`labs/part2-benchmark`, `labs/part3-deception-tarpit`). Pass `--safe-permissions` anywhere else.
- **OTLP authentication & plaintext storage**: Standalone Aspire persists telemetry unencrypted in local SQLite. Always use `scripts/start_aspire_hardened.*` (`ApiKey` mode) and set `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` if testing with non-dummy prompts.

---

## License

Released under the [MIT License](./LICENSE) — Copyright (c) 2026 Jamyson Vetter.
