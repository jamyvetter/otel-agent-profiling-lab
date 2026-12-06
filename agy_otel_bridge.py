#!/usr/bin/env python3
"""OpenTelemetry OTLP/HTTP bridge for Antigravity CLI (agy --output-format stream-json).

Wraps headless Antigravity CLI runs, records the raw NDJSON event stream, maps
nested `init`, `step_update`, and `result` events to OpenTelemetry `gen_ai.*`
spans (including reasoning and prompt-cache tokens), exports them over OTLP/HTTP
(honoring `OTEL_EXPORTER_OTLP_HEADERS` such as `x-otlp-api-key`), and writes a
compact JSON summary report.

Security notice:
    By default this bridge passes `--dangerously-skip-permissions` to match the
    reproducible disposable lab protocols from Parts 2 & 3. Never run headless
    permission bypass against production codebases, secrets, or untrusted hosts;
    pass `--safe-permissions` to retain interactive/review guardrails.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any, TextIO

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

BRIDGE_VERSION = "1.1.0"
TERMINAL_STATES = frozenset({"DONE", "COMPLETED", "ERROR", "FAILED"})
ERROR_STATES = frozenset({"ERROR", "FAILED"})


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="OpenTelemetry OTLP/HTTP bridge for Antigravity CLI (agy stream-json)."
    )
    parser.add_argument("--model", required=True, help="Antigravity model identifier.")
    parser.add_argument("--label", required=True, help="Benchmark or experiment run label.")
    parser.add_argument("--prompt", required=True, help="Prompt passed to `agy -p`.")
    parser.add_argument(
        "--endpoint",
        default=os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318"),
        help="Base OTLP/HTTP endpoint (default: $OTEL_EXPORTER_OTLP_ENDPOINT or http://localhost:4318).",
    )
    parser.add_argument(
        "--service-name",
        default=os.environ.get("OTEL_SERVICE_NAME", "antigravity-cli-lab"),
        help="OTel `service.name` resource attribute (default: $OTEL_SERVICE_NAME or antigravity-cli-lab).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("."),
        help="Directory for `trace_<label>.ndjson` and `summary_<label>.json` (default: current directory).",
    )
    parser.add_argument(
        "--safe-permissions",
        action="store_true",
        help="Omit `--dangerously-skip-permissions` when invoking `agy`.",
    )
    return parser.parse_args(argv)


def should_capture_content() -> bool:
    """Return whether prompt, response, and tool-argument content should be attached to spans.

    Set `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` to keep
    sensitive prompts and tool arguments out of local SQLite/OTLP storage.
    """
    raw = os.environ.get("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def set_usage_attrs(span: trace.Span, usage: dict[str, Any]) -> None:
    """Attach normalized `gen_ai.usage.*` and `agy.usage.*` attributes to a span."""
    mapping = {
        "input_tokens": "gen_ai.usage.input_tokens",
        "output_tokens": "gen_ai.usage.output_tokens",
        "thinking_tokens": "gen_ai.usage.reasoning_tokens",
        "cache_read_tokens": "gen_ai.usage.cache_read.input_tokens",
        "total_tokens": "agy.usage.total_tokens",
    }
    for src_key, otel_key in mapping.items():
        val = usage.get(src_key)
        if val is not None:
            span.set_attribute(otel_key, int(val))


def build_command(args: argparse.Namespace) -> list[str]:
    """Build the Antigravity CLI subprocess invocation."""
    agy_bin = shutil.which("agy") or "agy"
    cmd = [agy_bin, "-p", args.prompt, "--model", args.model]
    if not args.safe_permissions:
        cmd.append("--dangerously-skip-permissions")
    cmd.extend(["--output-format", "stream-json"])
    return cmd


def process_ndjson_stream(
    lines: Iterable[str],
    *,
    tracer: trace.Tracer,
    root_span: trace.Span,
    root_ctx: Any,
    model: str,
    run_start_ns: int,
    capture_content: bool = True,
    raw_log_file: TextIO | None = None,
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """Parse an `agy --output-format stream-json` NDJSON stream into child OTel spans."""
    seen_done_steps: set[int] = set()
    tools_called: list[str] = []
    tool_details: list[dict[str, Any]] = []
    result_data: dict[str, Any] = {}

    for raw_line in lines:
        if raw_log_file is not None:
            raw_log_file.write(raw_line)
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue

        etype = evt.get("event")

        if etype == "init":
            init_info = evt.get("init") or {}
            if conv_id := evt.get("conversation_id"):
                root_span.set_attribute("gen_ai.conversation.id", str(conv_id))
            if perm := init_info.get("permission_mode"):
                root_span.set_attribute("agy.permission_mode", str(perm))
            if isinstance(init_info.get("tools"), list):
                root_span.set_attribute("agy.tools.available_count", len(init_info["tools"]))

        elif etype == "step_update":
            su = evt.get("step_update") or {}
            step_idx = int(su.get("step_index", -1))
            state = str(su.get("state", "")).upper()
            stype = su.get("step_type")
            if stype == "user_input" or state not in TERMINAL_STATES:
                continue

            if step_idx >= 0 and step_idx in seen_done_steps:
                continue
            if step_idx >= 0:
                seen_done_steps.add(step_idx)

            dur = float(su.get("duration_seconds") or 0.0)
            end_ns = time.time_ns()
            start_ns = max(run_start_ns, end_ns - int(dur * 1e9))

            if stype == "agent_response":
                usage = su.get("usage") or {}
                sp = tracer.start_span(
                    f"chat {model}",
                    context=root_ctx,
                    kind=SpanKind.CLIENT,
                    start_time=start_ns,
                )
                sp.set_attribute("gen_ai.operation.name", "chat")
                sp.set_attribute("gen_ai.request.model", model)
                sp.set_attribute("agy.step_index", step_idx)
                if isinstance(usage, dict):
                    set_usage_attrs(sp, usage)
                if state in ERROR_STATES:
                    sp.set_status(Status(StatusCode.ERROR, "AGENT_RESPONSE_ERROR"))
                sp.end(end_time=end_ns)

            elif stype == "tool":
                tname = str(su.get("tool_name") or "unknown")
                tinfo = su.get("tool_info") or {}
                params_str = json.dumps(tinfo.get("parameters", {}))[:300]
                tools_called.append(tname)
                tool_details.append(
                    {
                        "tool": tname,
                        "state": state,
                        "duration_s": round(dur, 3),
                        "params": params_str if capture_content else "<redacted>",
                    }
                )
                sp = tracer.start_span(
                    f"execute_tool {tname}",
                    context=root_ctx,
                    kind=SpanKind.INTERNAL,
                    start_time=start_ns,
                )
                sp.set_attribute("gen_ai.operation.name", "execute_tool")
                sp.set_attribute("gen_ai.tool.name", tname)
                if capture_content:
                    sp.set_attribute("agy.tool.parameters", params_str)
                if state in ERROR_STATES:
                    err = tinfo.get("error") or {}
                    sp.set_status(
                        Status(StatusCode.ERROR, str(err.get("message", "TOOL_ERROR"))[:200])
                    )
                    sp.set_attribute("error.type", str(err.get("type", "TOOL_ERROR")))
                sp.end(end_time=end_ns)

        elif etype == "result":
            result_data = evt.get("result") or {}

    return tools_called, tool_details, result_data


def run_bridged_session(args: argparse.Namespace) -> int:
    """Run one instrumented Antigravity CLI invocation and export its trace to OTLP/HTTP."""
    capture_content = should_capture_content()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": args.service_name,
                "service.instance.id": str(uuid.uuid4()),
                "agy.model": args.model,
                "benchmark.label": args.label,
            }
        )
    )
    # OTLPSpanExporter automatically honors OTEL_EXPORTER_OTLP_HEADERS (e.g. x-otlp-api-key).
    exporter = OTLPSpanExporter(endpoint=f"{args.endpoint.rstrip('/')}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    tracer = trace.get_tracer("agy-otel-bridge", BRIDGE_VERSION)

    cmd = build_command(args)
    raw_log = args.output_dir / f"trace_{args.label}.ndjson"
    summary_path = args.output_dir / f"summary_{args.label}.json"

    wall_start = time.perf_counter()
    run_start_ns = time.time_ns()
    root_span = tracer.start_span(
        f"invoke_agent {args.label} ({args.model})",
        kind=SpanKind.INTERNAL,
        start_time=run_start_ns,
    )
    root_span.set_attribute("gen_ai.operation.name", "invoke_agent")
    root_span.set_attribute("gen_ai.request.model", args.model)
    root_span.set_attribute("benchmark.label", args.label)
    if capture_content:
        root_span.set_attribute("gen_ai.input.messages", args.prompt)
    root_ctx = trace.set_span_in_context(root_span)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None

    try:
        with raw_log.open("w", encoding="utf-8") as log_fh:
            tools_called, tool_details, result_data = process_ndjson_stream(
                proc.stdout,
                tracer=tracer,
                root_span=root_span,
                root_ctx=root_ctx,
                model=args.model,
                run_start_ns=run_start_ns,
                capture_content=capture_content,
                raw_log_file=log_fh,
            )
    finally:
        stderr_txt = proc.stderr.read() if proc.stderr else ""
        rc = proc.wait()

    wall_seconds = round(time.perf_counter() - wall_start, 3)
    usage = result_data.get("usage") or {}
    if capture_content:
        root_span.set_attribute("gen_ai.output.messages", str(result_data.get("response") or "")[:3000])
    if isinstance(usage, dict):
        set_usage_attrs(root_span, usage)
    if (dur := result_data.get("duration_seconds")) is not None:
        root_span.set_attribute("agy.duration_seconds", float(dur))
    root_span.set_attribute("agy.num_turns", int(result_data.get("num_turns", 0)))

    if rc != 0 or str(result_data.get("status", "")).upper() != "SUCCESS":
        root_span.set_status(Status(StatusCode.ERROR, f"rc={rc} {stderr_txt[:200]}".strip()))
        if stderr_txt.strip():
            root_span.set_attribute("agy.stderr", stderr_txt.strip()[:512])

    root_span.end(end_time=time.time_ns())
    provider.force_flush()
    provider.shutdown()

    summary = {
        "label": args.label,
        "model": args.model,
        "status": result_data.get("status", f"RC_{rc}"),
        "duration_s": round(float(result_data.get("duration_seconds") or 0.0), 2),
        "bridge_wall_s": wall_seconds,
        "turns": result_data.get("num_turns", 0),
        "tools_called": tools_called,
        "tool_details": tool_details,
        "usage": usage,
        "response": result_data.get("response", "") if capture_content else "<redacted>",
    }
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[{args.label}] model={args.model} status={summary['status']} "
        f"dur={summary['duration_s']}s wall={wall_seconds}s tools={len(tools_called)} "
        f"in={usage.get('input_tokens', 0)} out={usage.get('output_tokens', 0)} "
        f"think={usage.get('thinking_tokens', 0)}"
    )
    return rc


def main(argv: list[str] | None = None) -> int:
    return run_bridged_session(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
