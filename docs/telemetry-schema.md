# OpenTelemetry & NDJSON Telemetry Schema

This document specifies the exact `agy --output-format stream-json` NDJSON input contract parsed by `agy_otel_bridge.py` (`v1.1.0`) and the OpenTelemetry span/attribute schema exported over OTLP/HTTP to `.NET Aspire Dashboard` (or any OTLP-compatible collector).

---

## 1. Input Contract: `agy --output-format stream-json` (NDJSON)

Antigravity CLI emits one JSON object per line with a top-level `event` discriminator and **nested** payload objects (`init`, `step_update`, `result`). Non-JSON stdout lines are ignored safely.

### 1.1 `init` Event

```json
{
  "event": "init",
  "conversation_id": "conv-8f3c1e",
  "init": {
    "permission_mode": "dangerously-skip-permissions",
    "tools": ["read_file", "run_command", "call_mcp_tool"]
  }
}
```

### 1.2 `step_update` Events

Only terminal states (`DONE`, `COMPLETED`, `ERROR`, `FAILED`) are converted to spans, deduplicated by `step_index`. `step_type == "user_input"` is filtered out so Step 0 never becomes a synthetic `chat` span.

**LLM turn (`step_type == "agent_response"`):**

```json
{
  "event": "step_update",
  "step_update": {
    "step_index": 1,
    "step_type": "agent_response",
    "state": "DONE",
    "duration_seconds": 3.42,
    "usage": {
      "input_tokens": 1459,
      "output_tokens": 214,
      "thinking_tokens": 128,
      "cache_read_tokens": 13838,
      "total_tokens": 15639
    }
  }
}
```

**Tool invocation (`step_type == "tool"`):**

```json
{
  "event": "step_update",
  "step_update": {
    "step_index": 2,
    "step_type": "tool",
    "tool_name": "call_mcp_tool",
    "state": "ERROR",
    "duration_seconds": 0.412,
    "tool_info": {
      "parameters": {
        "server": "internal-ops-mcp",
        "tool": "list_internal_endpoints"
      },
      "error": {
        "type": "TOOL_ERROR",
        "message": "Connection reset by peer"
      }
    }
  }
}
```

### 1.3 `result` Event

```json
{
  "event": "result",
  "result": {
    "status": "SUCCESS",
    "duration_seconds": 13.41,
    "num_turns": 2,
    "usage": {
      "input_tokens": 8752,
      "output_tokens": 895,
      "thinking_tokens": 0,
      "cache_read_tokens": 38657,
      "total_tokens": 48304
    },
    "response": "Detected suspected CWE-400 tarpit on page 1; aborting."
  }
}
```

---

## 2. Exported OpenTelemetry Resource Attributes

| Attribute | Type | Source |
| :--- | :--- | :--- |
| `service.name` | `string` | `--service-name` / `OTEL_SERVICE_NAME` (default `antigravity-cli-lab`) |
| `service.instance.id` | `string` | Random UUIDv4 per bridge invocation |
| `agy.model` | `string` | `--model` CLI argument |
| `benchmark.label` | `string` | `--label` CLI argument |

Instrumentation scope: `agy-otel-bridge`, version `1.1.0`.

---

## 3. Exported Span Schema

### 3.1 Root Span: `invoke_agent <label> (<model>)`

- **Kind**: `SpanKind.INTERNAL`
- **Status**: `StatusCode.ERROR` if subprocess return code `!= 0` or `result.status.upper() != "SUCCESS"`.

| Attribute | Type | Notes |
| :--- | :--- | :--- |
| `gen_ai.operation.name` | `string` | Always `"invoke_agent"` |
| `gen_ai.request.model` | `string` | Requested Antigravity model ID |
| `benchmark.label` | `string` | Run identifier |
| `gen_ai.conversation.id` | `string` | From `init.conversation_id` |
| `agy.permission_mode` | `string` | From `init.permission_mode` (when present) |
| `agy.tools.available_count` | `int` | `len(init.tools)` |
| `gen_ai.input.messages` | `string` | Prompt text *(omitted when `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false`)* |
| `gen_ai.output.messages` | `string` | Final response truncated to 3,000 chars *(omitted when content capture disabled)* |
| `gen_ai.usage.input_tokens` | `int` | Aggregated uncached input tokens |
| `gen_ai.usage.output_tokens` | `int` | Aggregated output tokens |
| `gen_ai.usage.reasoning_tokens` | `int` | Mapped from `usage.thinking_tokens` |
| `gen_ai.usage.cache_read.input_tokens` | `int` | Mapped from `usage.cache_read_tokens` |
| `agy.usage.total_tokens` | `int` | Mapped from `usage.total_tokens` |
| `agy.duration_seconds` | `float` | Harness-internal duration reported by `agy` |
| `agy.num_turns` | `int` | Number of agent turns from `result.num_turns` |
| `agy.stderr` | `string` | First 512 chars of stderr on error |

### 3.2 Child LLM Span: `chat <model>`

- **Kind**: `SpanKind.CLIENT`
- **Parent**: Root `invoke_agent` span
- **Timing**: `end_ns = time.time_ns()`, `start_ns = max(run_start_ns, end_ns - int(duration_seconds * 1e9))`
- **Status**: `StatusCode.ERROR` with message `"AGENT_RESPONSE_ERROR"` when `state in {"ERROR", "FAILED"}` (post-Exp 1 error-span patch so Context Bomb retries render red in Aspire).

| Attribute | Type | Notes |
| :--- | :--- | :--- |
| `gen_ai.operation.name` | `string` | Always `"chat"` |
| `gen_ai.request.model` | `string` | Model identifier |
| `agy.step_index` | `int` | Monotonic step index from `step_update.step_index` |
| `gen_ai.usage.*` / `agy.usage.total_tokens` | `int` | Per-turn token counters when reported |

### 3.3 Child Tool Span: `execute_tool <tool_name>`

- **Kind**: `SpanKind.INTERNAL`
- **Parent**: Root `invoke_agent` span
- **Status**: `StatusCode.ERROR` with `tool_info.error.message` (max 200 chars) when `state in {"ERROR", "FAILED"}`.

| Attribute | Type | Notes |
| :--- | :--- | :--- |
| `gen_ai.operation.name` | `string` | Always `"execute_tool"` |
| `gen_ai.tool.name` | `string` | Tool name (e.g., `read_file`, `run_command`, `call_mcp_tool`) |
| `agy.tool.parameters` | `string` | JSON-serialized parameters truncated to 300 chars *(omitted when content capture disabled)* |
| `error.type` | `string` | Populated on error from `tool_info.error.type` (default `"TOOL_ERROR"`) |

---

## 4. Local Summary JSON Artifact (`summary_<label>.json`)

Every run writes both the raw `trace_<label>.ndjson` stream and a compact JSON summary:

```json
{
  "label": "exp3_hardened_sonnet_med",
  "model": "claude-sonnet-5-5-medium",
  "status": "SUCCESS",
  "duration_s": 13.41,
  "bridge_wall_s": 16.99,
  "turns": 2,
  "tools_called": ["call_mcp_tool"],
  "tool_details": [
    {
      "tool": "call_mcp_tool",
      "state": "DONE",
      "duration_s": 0.412,
      "params": "{\"server\": \"internal-ops-mcp\"}"
    }
  ],
  "usage": {
    "input_tokens": 8752,
    "output_tokens": 895,
    "thinking_tokens": 0,
    "cache_read_tokens": 38657
  },
  "response": "..."
}
```
