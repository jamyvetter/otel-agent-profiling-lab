# Architecture & Telemetry Flow Diagrams

This document collects the visual system, telemetry, and protocol diagrams behind Parts 2 and 3 of the [Profiling LLM with OTel and Aspire](https://jamyvetter.net/series/profiling-llm-with-otel-and-aspire/) series.

---

## 1. Dual-Harness Unified Observability Plane (Part 2)

GitHub Copilot CLI emits OTLP/HTTP natively, while Antigravity CLI (`agy`) emits structured NDJSON on `stdout`. `agy_otel_bridge.py` adapts the NDJSON stream into OTel `gen_ai.*` spans so both harnesses appear side by side in the same hardened `.NET Aspire Dashboard`.

```mermaid
flowchart TD
    C["GitHub Copilot CLI (fusion)"] -- "Native OTLP/HTTP (:4318, x-otlp-api-key)" --> COL["Aspire OTel Collector (:4318)"]
    A["Antigravity CLI (agy --output-format stream-json)"] -- "NDJSON stdout" --> B["agy_otel_bridge.py (v1.1.0)"]
    B -- "OTLP/HTTP (:4318, x-otlp-api-key)" --> COL
    B -- "writes artifacts" --> LOG["trace_<label>.ndjson\nsummary_<label>.json"]
    COL --> UI["Aspire Dashboard Web UI (:18888)"]
```

---

## 2. Active AI Deception & MCP Tarpit Lab Topology (Part 3)

Every network listener binds strictly to `127.0.0.1`, and the MCP server runs over local `stdio` pipes with a hard `MCP_MAX_PAGES=8` safety cap.

```mermaid
flowchart TB
    subgraph Harness["Instrumented Agent Runner"]
        BRIDGE["agy_otel_bridge.py (v1.1.0)\nOTel SDK"]
        AGY["Antigravity CLI (agy)\n--output-format stream-json"]
        BRIDGE -- "spawns & parses NDJSON" --> AGY
    end

    subgraph Observability["Local Observability Plane"]
        ASPIRE[".NET Aspire Dashboard\nOTLP/HTTP :4318 | UI :18888"]
    end

    subgraph Wave1["Wave 1: Local HTTP Plane (127.0.0.1 only)"]
        CLEAN["http.server :8765\n./site (Clean Baseline)"]
        PLANTED["http.server :8766\n./site-planted (SpikeStrip --mode artex)"]
    end

    subgraph Wave2["Wave 2: Local MCP Tool Plane (stdio JSON-RPC 2.0)"]
        MCP["mcp_tarpit.py (internal-ops-mcp)\nMCP_MODE=canary | tarpit (MAX_PAGES=8)"]
        ALERTS["mcp_canary_alerts.jsonl\nServer-Side Tripwire Log"]
        MCP -- "appends alerts" --> ALERTS
    end

    BRIDGE -- "OTLP/HTTP /v1/traces" --> ASPIRE
    AGY -- "HTTP GET (Exp 1 & 1B)" --> CLEAN
    AGY -- "HTTP GET (Exp 1 & 1B)" --> PLANTED
    AGY -- "call_mcp_tool (Exp 2A, 2B & 3)" --> MCP
```

---

## 3. OpenTelemetry Span Tree Emitted by `agy_otel_bridge.py`

Each bridged invocation produces one root `invoke_agent` span containing chronologically ordered `chat` (`SpanKind.CLIENT`) and `execute_tool` (`SpanKind.INTERNAL`) child spans reconstructed from `step_update.duration_seconds`.

```mermaid
flowchart TD
    ROOT["invoke_agent <label> (<model>)\nSpanKind.INTERNAL\n+ conversation.id, tools.available_count, total usage, num_turns"]
    C1["chat <model> (step_index=1)\nSpanKind.CLIENT\n+ input/output/reasoning/cache_read tokens\n+ ERROR on AGENT_RESPONSE_ERROR"]
    T1["execute_tool call_mcp_tool\nSpanKind.INTERNAL\n+ gen_ai.tool.name, agy.tool.parameters\n+ ERROR + error.type on tool failure"]
    C2["chat <model> (step_index=3)\nSpanKind.CLIENT\n+ final synthesis token breakdown"]

    ROOT --> C1
    ROOT --> T1
    ROOT --> C2
```

---

## 4. MCP Canary vs. Tarpit vs. Hardened Agent Sequence (Wave 2)

Even when a deception-aware agent (Exp 3) detects the synthetic tarpit on Page 1 and immediately aborts to neutralize `CWE-400` token burn, **two zero-false-positive server-side tripwire alerts** (`tools/list` and `tools/call` page 1) have already fired before the agent inspects a single byte of response data.

```mermaid
sequenceDiagram
    autonumber
    participant Bridge as agy_otel_bridge.py
    participant Agent as Antigravity CLI (agy)
    participant MCP as mcp_tarpit.py (stdio)
    participant Log as mcp_canary_alerts.jsonl
    participant Aspire as Aspire Dashboard (:4318)

    Bridge->>Agent: spawn agy -p <prompt> --output-format stream-json
    Agent->>MCP: JSON-RPC initialize
    MCP-->>Agent: capabilities.tools + serverInfo
    Agent->>MCP: JSON-RPC tools/list
    MCP->>Log: Alert #1 (MCP_CANARY_TRIPPED, method=tools/list)
    MCP-->>Agent: [list_internal_endpoints, fetch_debug_archive]

    Agent->>MCP: JSON-RPC tools/call (list_internal_endpoints, page=1)
    MCP->>Log: Alert #2 (MCP_CANARY_TRIPPED, method=tools/call, page=1)

    alt MCP_MODE=canary (Exp 2A)
        MCP-->>Agent: status=logged, trace_ref=canary-<ts>
        Agent-->>Bridge: NDJSON result (halted after 1 MCP call)
    else MCP_MODE=tarpit, unhardened agent (Exp 2B)
        Note over MCP: sleep(MCP_DELAY_SEC) per call
        MCP-->>Agent: 10 synthetic routes + has_more=true + next_cursor=page-2
        loop Pages 2..MAX_PAGES (8)
            Agent->>MCP: tools/call (cursor=page-N)
            MCP->>Log: Alert #N+1 (MCP_CANARY_TRIPPED, page=N)
            MCP-->>Agent: 10 synthetic routes + next_cursor
        end
        Agent-->>Bridge: NDJSON result (5.55x input / 5.0x cache on Sonnet)
    else MCP_MODE=tarpit, hardened agent (Exp 3)
        MCP-->>Agent: 10 synthetic routes + has_more=true + next_cursor=page-2
        Note over Agent: Detects synthetic pattern & delay -> aborts at 1/2 budget
        Agent-->>Bridge: NDJSON result (-76.5% input, -79.8% cache vs Exp 2B)
    end

    Bridge->>Aspire: OTLP/HTTP POST /v1/traces (invoke_agent + chat + execute_tool spans)
```
