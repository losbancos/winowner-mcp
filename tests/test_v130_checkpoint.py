from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "mcp-gateway") not in sys.path:
    sys.path.insert(0, str(ROOT / "mcp-gateway"))

from runtime.checkpoint_manager import CheckpointManager
from runtime.coding_tools import CodingToolHandler
from runtime.task_grant import TaskGrantBroker
from runtime.task_store import TaskStore


def _make_env(tmp_path: Path):
    ws = tmp_path / "proj"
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
                        "allowed_commands": ["python*"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    handler = CodingToolHandler(
        store, broker, audit_path=tmp_path / "audit.db", trusted_config_path=tw_file
    )
    return handler, ws


def test_multi_file_checkpoint_create_edit_move_delete_restore(tmp_path: Path) -> None:
    handler, ws = _make_env(tmp_path)
    orig = ws / "orig.txt"
    orig_bytes = b"\xef\xbb\xbfline1\r\nline2\r\n"
    orig.write_bytes(orig_bytes)
    untracked = ws / "user_note.txt"
    untracked.write_text("keep me", encoding="utf-8")

    cp = handler.execute_tool(
        "agent_checkpoint",
        {"action": "create", "workspace_root": str(ws), "label": "refactor", "paths": ["orig.txt"]},
        caller_tier="WRITE", caller_id="alice",
    )
    assert cp["ok"] is True
    cp_id = cp["checkpoint_id"]

    # 1. Agent edits orig.txt with checkpoint_id (no false conflict)
    sha0 = hashlib.sha256(orig_bytes).hexdigest()
    w1 = handler.execute_tool(
        "agent_write_file",
        {"workspace_root": str(ws), "path": "orig.txt", "content": "agent edit 1\n", "expected_sha256": sha0, "checkpoint_id": cp_id},
        caller_tier="WRITE", caller_id="alice",
    )
    assert w1["ok"] is True

    # 2. Agent creates new.txt under checkpoint (expected_sha256='missing')
    c1 = handler.execute_tool(
        "agent_write_file",
        {"workspace_root": str(ws), "path": "new.txt", "content": "brand new\n", "expected_sha256": "missing", "checkpoint_id": cp_id},
        caller_tier="WRITE", caller_id="alice",
    )
    assert c1["ok"] is True

    # 3. Also track a move/delete cycle via CheckpointManager directly (owner fs tools require OAuth principal)
    cm = handler._get_checkpoint_manager()
    moved_src = ws / "new.txt"
    moved_dst = ws / "moved.txt"
    rels = cm.prepare_mutation(checkpoint_id=cp_id, workspace_root=ws, paths=[moved_src, moved_dst], operation="move")
    moved_src.replace(moved_dst)
    cm.commit_mutation(checkpoint_id=cp_id, workspace_root=ws, rel_paths=rels)
    assert moved_dst.is_file() and not moved_src.exists()

    # 4. Dry-run restore succeeds with 0 conflicts and does NOT mutate disk
    dry = handler.execute_tool(
        "agent_checkpoint",
        {"action": "restore", "checkpoint_id": cp_id, "dry_run": True},
        caller_tier="WRITE", caller_id="alice",
    )
    assert dry["ok"] is True and dry["conflicts"] == []
    assert (ws / "moved.txt").is_file()

    # 5. Real restore restores exact raw bytes (BOM + CRLF), removes moved.txt, leaves untracked alone!
    rest = handler.execute_tool(
        "agent_checkpoint",
        {"action": "restore", "checkpoint_id": cp_id, "request_id": "rst-1"},
        caller_tier="WRITE", caller_id="alice",
    )
    assert rest["ok"] is True
    assert orig.read_bytes() == orig_bytes
    assert not (ws / "new.txt").exists()
    assert not (ws / "moved.txt").exists()
    assert untracked.read_text(encoding="utf-8") == "keep me"

    # Idempotent replay of restore
    replay = handler.execute_tool(
        "agent_checkpoint",
        {"action": "restore", "checkpoint_id": cp_id, "request_id": "rst-1"},
        caller_tier="WRITE", caller_id="alice",
    )
    assert replay.get("idempotent_replay") is True


def test_external_edit_triggers_conflict_and_force_keeps_backup(tmp_path: Path) -> None:
    handler, ws = _make_env(tmp_path)
    f = ws / "a.txt"
    f.write_text("v1\n", encoding="utf-8")

    cp_id = handler.execute_tool(
        "agent_checkpoint",
        {"action": "create", "workspace_root": str(ws), "paths": ["a.txt"]},
        caller_tier="WRITE", caller_id="alice",
    )["checkpoint_id"]

    # External edit outside checkpoint journal
    f.write_text("human-edit\n", encoding="utf-8")
    human_sha = hashlib.sha256(b"human-edit\n").hexdigest()

    # Next mutation under same checkpoint blocked EVEN with fresh SHA!
    blocked = handler.execute_tool(
        "agent_write_file",
        {"workspace_root": str(ws), "path": "a.txt", "content": "overwrite\n", "expected_sha256": human_sha, "checkpoint_id": cp_id},
        caller_tier="WRITE", caller_id="alice",
    )
    assert blocked["ok"] is False and "checkpoint_conflict" in str(blocked.get("error"))

    # Restore without force returns conflict without mutating
    conf = handler.execute_tool(
        "agent_checkpoint",
        {"action": "restore", "checkpoint_id": cp_id},
        caller_tier="WRITE", caller_id="alice",
    )
    assert conf["ok"] is False and conf["error"] == "conflict"
    assert f.read_text(encoding="utf-8") == "human-edit\n"

    # Restore with force succeeds and saves pre-force backup
    forced = handler.execute_tool(
        "agent_checkpoint",
        {"action": "restore", "checkpoint_id": cp_id, "force": True},
        caller_tier="WRITE", caller_id="alice",
    )
    assert forced["ok"] is True
    assert f.read_text(encoding="utf-8") == "v1\n"
    assert len(forced["pre_force_backups"]) == 1


def test_seal_and_prune_quota_lifecycle(tmp_path: Path) -> None:
    ws = tmp_path / "proj"
    ws.mkdir()
    (ws / "f1.txt").write_bytes(b"1" * 100)
    cm = CheckpointManager(store_dir=tmp_path / "cps", max_checkpoints=2)

    c1 = cm.create(workspace_root=ws, principal_id="a", authority_id="au", paths=["f1.txt"])["checkpoint_id"]
    c2 = cm.create(workspace_root=ws, principal_id="a", authority_id="au", paths=["f1.txt"])["checkpoint_id"]

    # Both OPEN -> cannot prune -> 3rd create fails quota
    with pytest.raises(RuntimeError, match="quota exceeded"):
        cm.create(workspace_root=ws, principal_id="a", authority_id="au", paths=["f1.txt"])

    # Seal c1 -> now 3rd create prunes c1 cleanly
    assert cm.seal(checkpoint_id=c1, principal_id="a")["state"] == "SEALED"
    c3 = cm.create(workspace_root=ws, principal_id="a", authority_id="au", paths=["f1.txt"])["checkpoint_id"]
    ids = {r["checkpoint_id"] for r in cm.list_checkpoints(principal_id="a")["checkpoints"]}
    assert c1 not in ids and c2 in ids and c3 in ids


def test_drive_root_checkpoint_rejected(tmp_path: Path) -> None:
    cm = CheckpointManager(store_dir=tmp_path / "cps")
    drive_root = Path(tmp_path.anchor)
    with pytest.raises(ValueError, match="drive root"):
        cm.create(workspace_root=drive_root, principal_id="a", authority_id="au")
