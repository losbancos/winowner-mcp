from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "mcp-gateway") not in sys.path:
    sys.path.insert(0, str(ROOT / "mcp-gateway"))

from gateway_server import serialize_autonomous_read_file_result
from runtime.agent_mcp_tools import AUTONOMOUS_TOOL_DEFINITIONS, CLOUD_AUTONOMOUS_TOOL_DEFINITIONS, AgentMCPToolHandler
from runtime.coding_tools import CODING_TOOL_DEFINITIONS, CodingToolHandler, MAX_FILE_BYTES
from runtime.task_grant import TaskGrantBroker
from runtime.task_store import TaskStore


def _make_coding_handler(tmp_path: Path) -> tuple[CodingToolHandler, Path]:
    ws = tmp_path / "ws"
    ws.mkdir()
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    broker = TaskGrantBroker(db_path=db)
    tw_file = tmp_path / "trusted_workspaces.json"
    tw_file.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "trusted_mode_enabled": True,
                "trusted_workspaces": [
                    {
                        "workspace_root": str(ws),
                        "include_subdirectories": True,
                        "allowed_tools": [
                            "read_file", "write_file", "edit_file", "create_directory",
                            "list_directory", "powershell_execute", "git_status", "git_diff",
                        ],
                        "allowed_commands": ["python*", "pytest*"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    handler = CodingToolHandler(
        store,
        broker,
        audit_path=tmp_path / "audit.db",
        trusted_config_path=tw_file,
    )
    return handler, ws


def test_task_logs_schema_exposes_cursor_and_paginates(tmp_path: Path) -> None:
    for defs in (AUTONOMOUS_TOOL_DEFINITIONS, CLOUD_AUTONOMOUS_TOOL_DEFINITIONS):
        props = defs["agent_task_logs"][1]["properties"]
        assert "after_log_id" in props
        assert "offset" in props
        assert props["after_log_id"]["type"] == "integer"
        assert props["offset"]["type"] == "integer"

    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    broker = TaskGrantBroker(db_path=db)
    handler = AgentMCPToolHandler(store=store, broker=broker)
    task = store.create_task(objective="cursor test", workspace_root=str(tmp_path), owner_id="local_owner")
    for i in range(5):
        store.log_event(task.task_id, "TEST", f"line-{i}", level="INFO")

    first = handler.execute_tool(
        "agent_task_logs",
        {"task_id": task.task_id, "limit": 2},
        caller_id="local_owner",
        surface="local",
    )
    assert first["count"] == 2
    assert first["has_more"] is True
    cursor = first["next_cursor"]
    assert cursor is not None

    second = handler.execute_tool(
        "agent_task_logs",
        {"task_id": task.task_id, "limit": 2, "after_log_id": cursor},
        caller_id="local_owner",
        surface="local",
    )
    assert second["count"] == 2
    ids1 = {row["log_id"] for row in first["logs"]}
    ids2 = {row["log_id"] for row in second["logs"]}
    assert ids1.isdisjoint(ids2)


def test_read_file_compact_vs_legacy_and_edge_cases(tmp_path: Path) -> None:
    props = CODING_TOOL_DEFINITIONS["agent_read_file"][1]["properties"]
    assert props["compact"]["type"] == "boolean"

    handler, ws = _make_coding_handler(tmp_path)
    sample = ws / "sample.txt"
    sample.write_bytes("tiếng Việt\r\nline2\r\nline3".encode("utf-8"))

    # Legacy (default compact=False) preserves file_text, text, content
    legacy = handler.execute_tool(
        "agent_read_file",
        {"workspace_root": str(ws), "path": "sample.txt", "start_line": 1, "end_line": 2},
        caller_tier="READ",
        surface="cloud_coding",
        caller_id="local_owner",
    )
    assert legacy["file_text"] == "tiếng Việt\r\nline2\r\n"
    assert legacy["text"] == legacy["file_text"]
    assert legacy["content"] == legacy["file_text"]
    wire_legacy = json.loads(serialize_autonomous_read_file_result({**legacy, "ok": True}))
    assert wire_legacy["file_text"] == legacy["file_text"]
    assert wire_legacy["text"] == legacy["file_text"]
    assert "content" not in wire_legacy

    # Compact omits duplicate text/content aliases both in handler and wire serializer
    compact = handler.execute_tool(
        "agent_read_file",
        {"workspace_root": str(ws), "path": "sample.txt", "start_line": 2, "end_line": 3, "compact": True},
        caller_tier="READ",
        surface="cloud_coding",
        caller_id="local_owner",
    )
    assert compact["compact"] is True
    assert compact["file_text"] == "line2\r\nline3"
    assert "text" not in compact
    assert "content" not in compact
    wire_compact = json.loads(serialize_autonomous_read_file_result({**compact, "ok": True}))
    assert wire_compact["file_text"] == "line2\r\nline3"
    assert "text" not in wire_compact
    assert "content" not in wire_compact

    # Empty file
    (ws / "empty.txt").write_bytes(b"")
    empty_res = handler.execute_tool(
        "agent_read_file",
        {"workspace_root": str(ws), "path": "empty.txt", "compact": True},
        caller_tier="READ",
        surface="cloud_coding",
        caller_id="local_owner",
    )
    assert empty_res["file_text"] == ""
    assert empty_res["total_lines"] == 0

    # Invalid range
    bad_range = handler.execute_tool(
        "agent_read_file",
        {"workspace_root": str(ws), "path": "sample.txt", "start_line": 3, "end_line": 1},
        caller_tier="READ",
        surface="cloud_coding",
        caller_id="local_owner",
    )
    assert bad_range.get("error") and "end_line cannot precede start_line" in str(bad_range["error"])

    # > 1 MiB file rejected even with line range
    (ws / "huge.txt").write_bytes(b"a\n" * ((MAX_FILE_BYTES // 2) + 10))
    huge_res = handler.execute_tool(
        "agent_read_file",
        {"workspace_root": str(ws), "path": "huge.txt", "start_line": 1, "end_line": 2},
        caller_tier="READ",
        surface="cloud_coding",
        caller_id="local_owner",
    )
    assert huge_res.get("error")
