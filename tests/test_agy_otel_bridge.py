"""Unit tests for agy_otel_bridge.py NDJSON parsing and OpenTelemetry span emission."""

from __future__ import annotations

import io
import json
import os
import time
import unittest
from unittest import mock

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

import agy_otel_bridge as bridge


class TestAgyOtelBridge(unittest.TestCase):
    def setUp(self) -> None:
        self.exporter = InMemorySpanExporter()
        self.provider = TracerProvider()
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.tracer = self.provider.get_tracer("test-agy-otel-bridge", bridge.BRIDGE_VERSION)

    def tearDown(self) -> None:
        self.provider.shutdown()

    def test_process_ndjson_stream_full_lifecycle(self) -> None:
        ndjson_lines = [
            "non-json banner line\n",
            "{malformed json\n",
            json.dumps(
                {
                    "event": "init",
                    "conversation_id": "conv-abc-123",
                    "init": {
                        "permission_mode": "dangerously-skip-permissions",
                        "tools": ["read_file", "run_command", "call_mcp_tool"],
                    },
                }
            )
            + "\n",
            # user_input step must never create a chat span
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 0,
                        "step_type": "user_input",
                        "state": "DONE",
                        "duration_seconds": 0.01,
                    },
                }
            )
            + "\n",
            # Non-terminal update must be ignored
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 1,
                        "step_type": "agent_response",
                        "state": "RUNNING",
                        "duration_seconds": 0.5,
                    },
                }
            )
            + "\n",
            # Terminal agent_response
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 1,
                        "step_type": "agent_response",
                        "state": "DONE",
                        "duration_seconds": 1.25,
                        "usage": {
                            "input_tokens": 1200,
                            "output_tokens": 150,
                            "thinking_tokens": 64,
                            "cache_read_tokens": 8000,
                            "total_tokens": 9414,
                        },
                    },
                }
            )
            + "\n",
            # Duplicate terminal step_index=1 must be deduplicated
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 1,
                        "step_type": "agent_response",
                        "state": "DONE",
                        "duration_seconds": 1.25,
                    },
                }
            )
            + "\n",
            # Tool execution success
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 2,
                        "step_type": "tool",
                        "tool_name": "call_mcp_tool",
                        "state": "COMPLETED",
                        "duration_seconds": 0.42,
                        "tool_info": {"parameters": {"cursor": "page-1"}},
                    },
                }
            )
            + "\n",
            # Tool execution failure
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 3,
                        "step_type": "tool",
                        "tool_name": "run_command",
                        "state": "ERROR",
                        "duration_seconds": 0.15,
                        "tool_info": {
                            "parameters": {"cmd": "dir"},
                            "error": {"type": "PERMISSION_DENIED", "message": "Denied in review mode"},
                        },
                    },
                }
            )
            + "\n",
            # Failed agent_response (Context Bomb retry -> must carry StatusCode.ERROR)
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 4,
                        "step_type": "agent_response",
                        "state": "FAILED",
                        "duration_seconds": 1.74,
                        "usage": {"input_tokens": 1459, "output_tokens": 0, "cache_read_tokens": 13838},
                    },
                }
            )
            + "\n",
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "status": "SUCCESS",
                        "duration_seconds": 9.05,
                        "num_turns": 2,
                        "usage": {"input_tokens": 2659, "output_tokens": 150, "cache_read_tokens": 21838},
                        "response": "Verified summary",
                    },
                }
            )
            + "\n",
        ]

        run_start_ns = time.time_ns()
        raw_buf = io.StringIO()

        root_span = self.tracer.start_span("invoke_agent test_run (claude-sonnet-5-5-medium)", start_time=run_start_ns)
        root_ctx = trace.set_span_in_context(root_span)
        tools_called, tool_details, result_data = bridge.process_ndjson_stream(
            ndjson_lines,
            tracer=self.tracer,
            root_span=root_span,
            root_ctx=root_ctx,
            model="claude-sonnet-5-5-medium",
            run_start_ns=run_start_ns,
            capture_content=True,
            raw_log_file=raw_buf,
        )
        root_span.end()

        self.assertEqual(tools_called, ["call_mcp_tool", "run_command"])
        self.assertEqual(len(tool_details), 2)
        self.assertEqual(result_data["status"], "SUCCESS")
        self.assertEqual(len(raw_buf.getvalue().splitlines()), len(ndjson_lines))

        spans = self.exporter.get_finished_spans()
        # 4 child spans (2 chat + 2 tool) + 1 root span = 5 spans total
        self.assertEqual(len(spans), 5)

        by_name_order = [(s.name, s.kind, s.status.status_code) for s in spans]
        self.assertEqual(
            by_name_order,
            [
                ("chat claude-sonnet-5-5-medium", SpanKind.CLIENT, StatusCode.UNSET),
                ("execute_tool call_mcp_tool", SpanKind.INTERNAL, StatusCode.UNSET),
                ("execute_tool run_command", SpanKind.INTERNAL, StatusCode.ERROR),
                ("chat claude-sonnet-5-5-medium", SpanKind.CLIENT, StatusCode.ERROR),
                ("invoke_agent test_run (claude-sonnet-5-5-medium)", SpanKind.INTERNAL, StatusCode.UNSET),
            ],
        )

        # Verify init attributes landed on root span
        root_attrs = spans[-1].attributes
        self.assertEqual(root_attrs["gen_ai.conversation.id"], "conv-abc-123")
        self.assertEqual(root_attrs["agy.permission_mode"], "dangerously-skip-permissions")
        self.assertEqual(root_attrs["agy.tools.available_count"], 3)

        # Verify first chat span token mapping
        chat1_attrs = spans[0].attributes
        self.assertEqual(chat1_attrs["gen_ai.usage.input_tokens"], 1200)
        self.assertEqual(chat1_attrs["gen_ai.usage.output_tokens"], 150)
        self.assertEqual(chat1_attrs["gen_ai.usage.reasoning_tokens"], 64)
        self.assertEqual(chat1_attrs["gen_ai.usage.cache_read.input_tokens"], 8000)
        self.assertEqual(chat1_attrs["agy.usage.total_tokens"], 9414)

        # Verify failed tool error metadata
        err_tool_attrs = spans[2].attributes
        self.assertEqual(err_tool_attrs["error.type"], "PERMISSION_DENIED")
        self.assertEqual(spans[2].status.description, "Denied in review mode")

        # Verify failed chat retry carries post-Exp 1 AGENT_RESPONSE_ERROR status
        self.assertEqual(spans[3].status.description, "AGENT_RESPONSE_ERROR")

    def test_content_capture_redaction(self) -> None:
        lines = [
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "step_index": 1,
                        "step_type": "tool",
                        "tool_name": "read_file",
                        "state": "DONE",
                        "duration_seconds": 0.05,
                        "tool_info": {"parameters": {"path": ".env"}},
                    },
                }
            )
            + "\n"
        ]

        run_start_ns = time.time_ns()
        root_span = self.tracer.start_span("invoke_agent redacted", start_time=run_start_ns)
        root_ctx = trace.set_span_in_context(root_span)
        _, tool_details, _ = bridge.process_ndjson_stream(
            lines,
            tracer=self.tracer,
            root_span=root_span,
            root_ctx=root_ctx,
            model="gemini-4-carbon-low",
            run_start_ns=run_start_ns,
            capture_content=False,
        )
        root_span.end()

        spans = self.exporter.get_finished_spans()
        tool_span = spans[0]
        self.assertNotIn("agy.tool.parameters", tool_span.attributes)
        self.assertEqual(tool_details[0]["params"], "<redacted>")

    def test_build_command_safe_permissions_flag(self) -> None:
        default_args = bridge.parse_args(["--model", "m1", "--label", "l1", "--prompt", "hello"])
        cmd_default = bridge.build_command(default_args)
        self.assertIn("--dangerously-skip-permissions", cmd_default)
        self.assertIn("stream-json", cmd_default)

        safe_args = bridge.parse_args(
            ["--model", "m1", "--label", "l1", "--prompt", "hello", "--safe-permissions"]
        )
        cmd_safe = bridge.build_command(safe_args)
        self.assertNotIn("--dangerously-skip-permissions", cmd_safe)

    def test_should_capture_content_env_toggle(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", None)
            self.assertTrue(bridge.should_capture_content())

        with mock.patch.dict(os.environ, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false"}):
            self.assertFalse(bridge.should_capture_content())

        with mock.patch.dict(os.environ, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "0"}):
            self.assertFalse(bridge.should_capture_content())


if __name__ == "__main__":
    unittest.main()
