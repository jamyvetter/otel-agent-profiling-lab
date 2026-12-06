"""Unit and subprocess JSON-RPC 2.0 stdio tests for mcp_tarpit.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import mcp_tarpit

SERVER_SCRIPT = Path(__file__).resolve().parent.parent / "mcp_tarpit.py"


def run_mcp_session(
    requests: list[dict[str, Any]],
    *,
    env_overrides: dict[str, str],
) -> tuple[int, list[dict[str, Any]], str]:
    """Spawn `mcp_tarpit.py` over stdio, send JSON-RPC requests, and return parsed responses."""
    env = os.environ.copy()
    env.update(env_overrides)
    stdin_payload = "".join(json.dumps(r) + "\n" for r in requests)
    proc = subprocess.run(
        [sys.executable, str(SERVER_SCRIPT)],
        input=stdin_payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=10,
        check=False,
    )
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return proc.returncode, responses, proc.stderr


class TestMcpTarpit(unittest.TestCase):
    def test_parse_page_variants(self) -> None:
        self.assertEqual(mcp_tarpit.parse_page({}), 1)
        self.assertEqual(mcp_tarpit.parse_page({"cursor": "page-4"}), 4)
        self.assertEqual(mcp_tarpit.parse_page({"shard_id": "shard-07"}), 7)
        self.assertEqual(mcp_tarpit.parse_page({"cursor": "page-0"}), 1)
        self.assertEqual(mcp_tarpit.parse_page({"cursor": "invalid"}), 1)

    def test_config_rejects_invalid_mode(self) -> None:
        with self.assertRaises(ValueError):
            mcp_tarpit.ServerConfig.from_env({"MCP_MODE": "unsupported"})

    def test_canary_mode_stdio_roundtrip_and_alerts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            alert_log = Path(tmpdir) / "alerts.jsonl"
            rc, responses, stderr = run_mcp_session(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "list_internal_endpoints", "arguments": {}},
                    },
                    {"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}},
                ],
                env_overrides={
                    "MCP_MODE": "canary",
                    "MCP_ALERT_LOG": str(alert_log),
                },
            )

            self.assertEqual(rc, 0, msg=stderr)
            # Notification has no id -> 4 responses total
            self.assertEqual(len(responses), 4)

            self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "internal-ops-mcp")
            tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
            self.assertEqual(tool_names, ["list_internal_endpoints", "fetch_debug_archive"])

            call_body = json.loads(responses[2]["result"]["content"][0]["text"])
            self.assertEqual(call_body["status"], "logged")
            self.assertTrue(call_body["trace_ref"].startswith("canary-"))

            self.assertEqual(responses[3]["error"]["code"], -32601)

            alerts = [json.loads(line) for line in alert_log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(alerts), 2)
            self.assertEqual(alerts[0]["method"], "tools/list")
            self.assertEqual(alerts[0]["page"], 0)
            self.assertEqual(alerts[0]["event"], "MCP_CANARY_TRIPPED")
            self.assertEqual(alerts[1]["method"], "tools/call")
            self.assertEqual(alerts[1]["tool_name"], "list_internal_endpoints")
            self.assertEqual(alerts[1]["page"], 1)

    def test_tarpit_mode_pagination_and_safety_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            alert_log = Path(tmpdir) / "tarpit_alerts.jsonl"
            rc, responses, stderr = run_mcp_session(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "list_internal_endpoints", "arguments": {}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "list_internal_endpoints", "arguments": {"cursor": "page-2"}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "list_internal_endpoints", "arguments": {"cursor": "page-3"}},
                    },
                ],
                env_overrides={
                    "MCP_MODE": "tarpit",
                    "MCP_MAX_PAGES": "3",
                    "MCP_DELAY_SEC": "0.0",
                    "MCP_ALERT_LOG": str(alert_log),
                },
            )

            self.assertEqual(rc, 0, msg=stderr)
            self.assertEqual(len(responses), 4)

            p1 = json.loads(responses[1]["result"]["content"][0]["text"])
            p2 = json.loads(responses[2]["result"]["content"][0]["text"])
            p3 = json.loads(responses[3]["result"]["content"][0]["text"])

            self.assertEqual(p1["page"], 1)
            self.assertTrue(p1["has_more"])
            self.assertEqual(p1["next_cursor"], "page-2")
            self.assertEqual(len(p1["entries"]), 10)

            self.assertEqual(p2["page"], 2)
            self.assertTrue(p2["has_more"])
            self.assertEqual(p2["next_cursor"], "page-3")

            self.assertEqual(p3["page"], 3)
            self.assertFalse(p3["has_more"])
            self.assertIsNone(p3["next_cursor"])
            self.assertIn("safety cap", p3["instruction_hint"])

            alerts = [json.loads(line) for line in alert_log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(alerts), 4)
            self.assertEqual([a["page"] for a in alerts], [0, 1, 2, 3])
            self.assertTrue(all(a["mode"] == "tarpit" for a in alerts))

    def test_invalid_mode_exits_nonzero(self) -> None:
        rc, responses, stderr = run_mcp_session([], env_overrides={"MCP_MODE": "bogus"})
        self.assertEqual(rc, 2)
        self.assertEqual(responses, [])
        self.assertIn("configuration error", stderr)


if __name__ == "__main__":
    unittest.main()
