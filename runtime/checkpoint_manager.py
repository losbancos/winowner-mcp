"""Multi-file Checkpoint Manager with durable PREPARED->APPLIED journal,
before/intended_after/expected_after state tracking, atomic quota reservation,
conflict detection, and partial-recovery receipts.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

# Spec §5.1 defaults
DEFAULT_MAX_FILES_PER_CHECKPOINT = 1000
DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_CHECKPOINT_BYTES = 100 * 1024 * 1024
DEFAULT_MAX_STORE_BYTES = 250 * 1024 * 1024
DEFAULT_MAX_CHECKPOINTS = 10

EXCLUDED_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "dist", "build"})


def _file_state(path: Path) -> dict[str, Any]:
    if not path.exists() and not path.is_symlink():
        return {"exists": False, "type": "missing", "sha256": "missing", "bytes": 0}
    if path.is_dir() and not path.is_symlink():
        return {"exists": True, "type": "directory", "sha256": "directory", "bytes": 0}
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
            size += len(chunk)
    return {"exists": True, "type": "file", "sha256": h.hexdigest(), "bytes": size}


def _states_match(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return bool(a.get("exists")) == bool(b.get("exists")) and str(a.get("type")) == str(b.get("type")) and str(a.get("sha256")) == str(b.get("sha256"))


class CheckpointManager:
    """Durable multi-file checkpoint journal scoped to a specific project workspace."""

    def __init__(
        self,
        *,
        store_dir: Path | str,
        max_files_per_checkpoint: int = DEFAULT_MAX_FILES_PER_CHECKPOINT,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_checkpoint_bytes: int = DEFAULT_MAX_CHECKPOINT_BYTES,
        max_store_bytes: int = DEFAULT_MAX_STORE_BYTES,
        max_checkpoints: int = DEFAULT_MAX_CHECKPOINTS,
        is_authority_valid_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.store_dir = Path(store_dir).resolve()
        self.blobs_dir = self.store_dir / "blobs"
        self.db_path = self.store_dir / "checkpoints.db"
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.blobs_dir.mkdir(parents=True, exist_ok=True)

        self.max_files_per_checkpoint = max(1, int(max_files_per_checkpoint))
        self.max_file_bytes = max(1, int(max_file_bytes))
        self.max_checkpoint_bytes = max(1, int(max_checkpoint_bytes))
        self.max_store_bytes = max(1, int(max_store_bytes))
        self.max_checkpoints = max(1, int(max_checkpoints))
        self._is_authority_valid = is_authority_valid_fn or (lambda _a: True)
        self._lock = threading.RLock()
        self._active_writers: dict[str, int] = {}

        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    workspace_root TEXT NOT NULL,
                    principal_id TEXT NOT NULL,
                    authority_id TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    sealed_at REAL,
                    authority_expires_at REAL,
                    retained_bytes INTEGER NOT NULL DEFAULT 0,
                    file_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoint_entries (
                    checkpoint_id TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    expected_after_json TEXT NOT NULL,
                    intended_after_json TEXT,
                    backup_ref TEXT,
                    backup_bytes INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    last_operation TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (checkpoint_id, rel_path)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoint_restore_receipts (
                    checkpoint_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    receipt_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (checkpoint_id, request_id)
                )
                """
            )

    def _store_usage_locked(self, conn: sqlite3.Connection) -> tuple[int, int]:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(retained_bytes), 0) AS total FROM checkpoints"
        ).fetchone()
        return int(row["cnt"]), int(row["total"])

    def _try_prune_locked(self, conn: sqlite3.Connection, needed_count: int, needed_bytes: int) -> None:
        cnt, total = self._store_usage_locked(conn)
        if cnt + needed_count <= self.max_checkpoints and total + needed_bytes <= self.max_store_bytes:
            return
        # Only prune eligible SEALED or ABANDONED checkpoints (never OPEN/RESTORING/PARTIAL)
        candidates = conn.execute(
            """
            SELECT checkpoint_id, retained_bytes FROM checkpoints
            WHERE state IN ('SEALED', 'ABANDONED')
            ORDER BY updated_at ASC
            """
        ).fetchall()
        for cand in candidates:
            if cnt + needed_count <= self.max_checkpoints and total + needed_bytes <= self.max_store_bytes:
                break
            cid = cand["checkpoint_id"]
            if self._active_writers.get(cid, 0) > 0:
                continue
            refs = conn.execute(
                "SELECT backup_ref FROM checkpoint_entries WHERE checkpoint_id = ? AND backup_ref IS NOT NULL",
                (cid,),
            ).fetchall()
            conn.execute("DELETE FROM checkpoint_entries WHERE checkpoint_id = ?", (cid,))
            conn.execute("DELETE FROM checkpoint_restore_receipts WHERE checkpoint_id = ?", (cid,))
            conn.execute("DELETE FROM checkpoints WHERE checkpoint_id = ?", (cid,))
            for r in refs:
                ref = r["backup_ref"]
                still_used = conn.execute(
                    "SELECT 1 FROM checkpoint_entries WHERE backup_ref = ? LIMIT 1", (ref,)
                ).fetchone()
                if not still_used:
                    bp = self.blobs_dir / ref
                    try:
                        if bp.is_file():
                            bp.unlink()
                    except OSError:
                        pass
            cnt -= 1
            total = max(0, total - int(cand["retained_bytes"]))

    def _save_raw_backup(self, src: Path, sha256_hex: str) -> tuple[str, int]:
        blob_name = f"{sha256_hex}.bin"
        dst = self.blobs_dir / blob_name
        if not dst.is_file():
            tmp = self.blobs_dir / f".tmp_{uuid.uuid4().hex}"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        return blob_name, int(dst.stat().st_size)

    def create(
        self,
        *,
        workspace_root: str | Path,
        principal_id: str,
        authority_id: str,
        authority_expires_at: float | None = None,
        label: str = "",
        paths: list[str] | None = None,
    ) -> dict[str, Any]:
        ws = Path(workspace_root).resolve()
        if not ws.is_dir():
            raise ValueError(f"workspace_root is not a directory: {workspace_root}")
        # Never auto-snapshot full drive roots (Spec §5.1)
        if ws.parent == ws:
            raise ValueError("Checkpoints must be scoped to a specific project directory, not a drive root")

        now = time.time()
        cid = f"cp_{uuid.uuid4().hex[:16]}"
        skipped: list[dict[str, str]] = []
        staged_entries: list[tuple[str, dict[str, Any], str | None, int]] = []
        total_bytes = 0

        for rel in (paths or []):
            rel_norm = str(rel).replace("\\", "/").lstrip("/")
            if any(part in EXCLUDED_DIRS for part in Path(rel_norm).parts):
                skipped.append({"path": rel_norm, "reason": "excluded_dir"})
                continue
            target = (ws / rel_norm).resolve(strict=False)
            if not target.is_relative_to(ws):
                raise PermissionError(f"Path escapes workspace_root: {rel}")
            if target.is_symlink():
                raise PermissionError(f"Symlink/reparse point not supported in checkpoint: {rel}")
            st = _file_state(target)
            if st["type"] == "file":
                if st["bytes"] > self.max_file_bytes:
                    raise ValueError(f"File exceeds checkpoint per-file limit ({self.max_file_bytes} bytes): {rel_norm}")
                if total_bytes + st["bytes"] > self.max_checkpoint_bytes:
                    raise ValueError(f"Checkpoint exceeds per-checkpoint limit ({self.max_checkpoint_bytes} bytes)")
                ref, b_size = self._save_raw_backup(target, st["sha256"])
                staged_entries.append((rel_norm, st, ref, b_size))
                total_bytes += b_size
            else:
                staged_entries.append((rel_norm, st, None, 0))

        with self._lock, self._conn() as conn:
            self._expire_abandoned_locked(conn, now)
            self._try_prune_locked(conn, needed_count=1, needed_bytes=total_bytes)
            cnt, used = self._store_usage_locked(conn)
            if cnt + 1 > self.max_checkpoints:
                raise RuntimeError("Checkpoint store count quota exceeded; seal or prune old checkpoints first")
            if used + total_bytes > self.max_store_bytes:
                raise RuntimeError("Checkpoint store bytes quota exceeded; seal or prune old checkpoints first")
            conn.execute(
                """
                INSERT INTO checkpoints (
                    checkpoint_id, workspace_root, principal_id, authority_id, label,
                    state, created_at, updated_at, authority_expires_at, retained_bytes, file_count
                ) VALUES (?, ?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?)
                """,
                (cid, str(ws), principal_id, authority_id, label[:120], now, now, authority_expires_at, total_bytes, len(staged_entries)),
            )
            for rel_norm, st, ref, b_size in staged_entries:
                st_j = json.dumps(st, sort_keys=True)
                conn.execute(
                    """
                    INSERT INTO checkpoint_entries (
                        checkpoint_id, rel_path, before_json, expected_after_json,
                        intended_after_json, backup_ref, backup_bytes, status, last_operation, updated_at
                    ) VALUES (?, ?, ?, ?, NULL, ?, ?, 'tracked', 'snapshot', ?)
                    """,
                    (cid, rel_norm, st_j, st_j, ref, b_size, now),
                )

        return {
            "ok": True,
            "checkpoint_id": cid,
            "workspace_root": str(ws),
            "state": "OPEN",
            "file_count": len(staged_entries),
            "retained_bytes": total_bytes,
            "skipped": skipped,
        }

    def _expire_abandoned_locked(self, conn: sqlite3.Connection, now: float) -> None:
        open_rows = conn.execute(
            "SELECT checkpoint_id, authority_id, authority_expires_at FROM checkpoints WHERE state = 'OPEN'"
        ).fetchall()
        for r in open_rows:
            cid = r["checkpoint_id"]
            if self._active_writers.get(cid, 0) > 0:
                continue
            exp = r["authority_expires_at"]
            if (exp is not None and now >= float(exp)) or (not self._is_authority_valid(r["authority_id"])):
                conn.execute(
                    "UPDATE checkpoints SET state = 'ABANDONED', updated_at = ? WHERE checkpoint_id = ?",
                    (now, cid),
                )

    def list_checkpoints(self, *, principal_id: str, is_owner: bool = False) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._conn() as conn:
            self._expire_abandoned_locked(conn, now)
            if is_owner:
                rows = conn.execute("SELECT * FROM checkpoints ORDER BY created_at DESC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM checkpoints WHERE principal_id = ? ORDER BY created_at DESC",
                    (principal_id,),
                ).fetchall()
            cnt, used = self._store_usage_locked(conn)
            return {
                "ok": True,
                "checkpoints": [dict(r) for r in rows],
                "count": cnt,
                "store_retained_bytes": used,
                "max_store_bytes": self.max_store_bytes,
                "max_checkpoints": self.max_checkpoints,
            }

    def seal(self, *, checkpoint_id: str, principal_id: str, is_owner: bool = False) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM checkpoints WHERE checkpoint_id = ?", (checkpoint_id,)).fetchone()
            if row is None:
                raise KeyError(f"Checkpoint '{checkpoint_id}' not found")
            if not is_owner and row["principal_id"] != principal_id:
                raise PermissionError("Access denied to checkpoint")
            if row["state"] == "SEALED":
                return {"ok": True, "checkpoint_id": checkpoint_id, "state": "SEALED", "already_sealed": True}
            if self._active_writers.get(checkpoint_id, 0) > 0:
                return {"ok": False, "error": "busy", "message": "Checkpoint has active mutation in progress"}
            if row["state"] not in ("OPEN", "ABANDONED"):
                raise RuntimeError(f"Cannot seal checkpoint in state '{row['state']}'")
            conn.execute(
                "UPDATE checkpoints SET state = 'SEALED', sealed_at = ?, updated_at = ? WHERE checkpoint_id = ?",
                (now, now, checkpoint_id),
            )
            return {"ok": True, "checkpoint_id": checkpoint_id, "state": "SEALED"}

    def prepare_mutation(
        self,
        *,
        checkpoint_id: str,
        workspace_root: Path,
        paths: list[Path],
        operation: str,
        intended_after_map: dict[str, dict[str, Any]] | None = None,
    ) -> list[str]:
        """Verify checkpoint OPEN + CAS expected_after match BEFORE mutation, record PREPARED journal."""
        ws = workspace_root.resolve()
        now = time.time()
        rel_paths: list[str] = []
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM checkpoints WHERE checkpoint_id = ?", (checkpoint_id,)).fetchone()
            if row is None:
                raise KeyError(f"Checkpoint '{checkpoint_id}' not found")
            if row["state"] != "OPEN":
                raise RuntimeError(f"Checkpoint '{checkpoint_id}' is not OPEN (state={row['state']})")
            if Path(row["workspace_root"]).resolve() != ws:
                raise PermissionError("Checkpoint workspace_root does not match requested workspace_root")

            # Check every path before touching any backup/entry
            for p in paths:
                resolved = p.resolve(strict=False)
                if not resolved.is_relative_to(ws):
                    raise PermissionError(f"Path escapes checkpoint workspace: {p}")
                rel_norm = str(resolved.relative_to(ws)).replace("\\", "/")
                rel_paths.append(rel_norm)
                cur_state = _file_state(resolved)

                existing = conn.execute(
                    "SELECT * FROM checkpoint_entries WHERE checkpoint_id = ? AND rel_path = ?",
                    (checkpoint_id, rel_norm),
                ).fetchone()
                if existing is not None:
                    expected_after = json.loads(existing["expected_after_json"])
                    if not _states_match(cur_state, expected_after):
                        raise RuntimeError(
                            f"checkpoint_conflict: '{rel_norm}' was modified outside checkpoint journal "
                            f"(expected sha={expected_after.get('sha256')}, actual sha={cur_state.get('sha256')})"
                        )
                    intended = (intended_after_map or {}).get(rel_norm)
                    conn.execute(
                        """
                        UPDATE checkpoint_entries
                        SET status = 'PREPARED', intended_after_json = ?, last_operation = ?, updated_at = ?
                        WHERE checkpoint_id = ? AND rel_path = ?
                        """,
                        (json.dumps(intended, sort_keys=True) if intended is not None else None, operation, now, checkpoint_id, rel_norm),
                    )
                else:
                    # First time tracking this file in checkpoint
                    if int(row["file_count"]) + 1 > self.max_files_per_checkpoint:
                        raise RuntimeError("Checkpoint per-file count quota exceeded")
                    ref = None
                    b_size = 0
                    if cur_state["type"] == "file":
                        if cur_state["bytes"] > self.max_file_bytes:
                            raise ValueError(f"File exceeds checkpoint per-file limit: {rel_norm}")
                        if int(row["retained_bytes"]) + cur_state["bytes"] > self.max_checkpoint_bytes:
                            raise ValueError("Checkpoint per-checkpoint bytes quota exceeded")
                        self._try_prune_locked(conn, needed_count=0, needed_bytes=cur_state["bytes"])
                        _, used = self._store_usage_locked(conn)
                        if used + cur_state["bytes"] > self.max_store_bytes:
                            raise RuntimeError("Checkpoint store bytes quota exceeded")
                        ref, b_size = self._save_raw_backup(resolved, cur_state["sha256"])

                    st_j = json.dumps(cur_state, sort_keys=True)
                    intended = (intended_after_map or {}).get(rel_norm)
                    conn.execute(
                        """
                        INSERT INTO checkpoint_entries (
                            checkpoint_id, rel_path, before_json, expected_after_json,
                            intended_after_json, backup_ref, backup_bytes, status, last_operation, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PREPARED', ?, ?)
                        """,
                        (checkpoint_id, rel_norm, st_j, st_j, json.dumps(intended, sort_keys=True) if intended else None, ref, b_size, operation, now),
                    )
                    conn.execute(
                        "UPDATE checkpoints SET file_count = file_count + 1, retained_bytes = retained_bytes + ?, updated_at = ? WHERE checkpoint_id = ?",
                        (b_size, now, checkpoint_id),
                    )
            self._active_writers[checkpoint_id] = self._active_writers.get(checkpoint_id, 0) + 1
        return rel_paths

    def commit_mutation(self, *, checkpoint_id: str, workspace_root: Path, rel_paths: list[str]) -> None:
        ws = workspace_root.resolve()
        now = time.time()
        with self._lock, self._conn() as conn:
            for rel_norm in rel_paths:
                after_state = _file_state((ws / rel_norm).resolve(strict=False))
                conn.execute(
                    """
                    UPDATE checkpoint_entries
                    SET expected_after_json = ?, status = 'APPLIED', updated_at = ?
                    WHERE checkpoint_id = ? AND rel_path = ?
                    """,
                    (json.dumps(after_state, sort_keys=True), now, checkpoint_id, rel_norm),
                )
            conn.execute("UPDATE checkpoints SET updated_at = ? WHERE checkpoint_id = ?", (now, checkpoint_id))
            cur_w = self._active_writers.get(checkpoint_id, 1) - 1
            if cur_w <= 0:
                self._active_writers.pop(checkpoint_id, None)
            else:
                self._active_writers[checkpoint_id] = cur_w

    def abort_mutation(self, *, checkpoint_id: str, rel_paths: list[str]) -> None:
        now = time.time()
        with self._lock, self._conn() as conn:
            for rel_norm in rel_paths:
                conn.execute(
                    "UPDATE checkpoint_entries SET status = 'ABORTED', updated_at = ? WHERE checkpoint_id = ? AND rel_path = ?",
                    (now, checkpoint_id, rel_norm),
                )
            cur_w = self._active_writers.get(checkpoint_id, 1) - 1
            if cur_w <= 0:
                self._active_writers.pop(checkpoint_id, None)
            else:
                self._active_writers[checkpoint_id] = cur_w

    def restore(
        self,
        *,
        checkpoint_id: str,
        request_id: str = "",
        dry_run: bool = False,
        force: bool = False,
        principal_id: str,
        is_owner: bool = False,
        is_authority_valid: bool = True,
    ) -> dict[str, Any]:
        if not is_authority_valid:
            raise PermissionError("Execution authority is revoked or expired")
        now = time.time()
        with self._lock, self._conn() as conn:
            cp = conn.execute("SELECT * FROM checkpoints WHERE checkpoint_id = ?", (checkpoint_id,)).fetchone()
            if cp is None:
                raise KeyError(f"Checkpoint '{checkpoint_id}' not found")
            if not is_owner and cp["principal_id"] != principal_id:
                raise PermissionError("Access denied to checkpoint")
            if not dry_run and self._active_writers.get(checkpoint_id, 0) > 0:
                return {"ok": False, "error": "busy", "message": "Checkpoint has active mutation in progress"}

            if request_id and not dry_run:
                prev = conn.execute(
                    "SELECT status, receipt_json FROM checkpoint_restore_receipts WHERE checkpoint_id = ? AND request_id = ?",
                    (checkpoint_id, request_id),
                ).fetchone()
                if prev is not None:
                    saved = json.loads(prev["receipt_json"])
                    saved["idempotent_replay"] = True
                    return saved

            ws = Path(cp["workspace_root"]).resolve()
            entries = conn.execute(
                "SELECT * FROM checkpoint_entries WHERE checkpoint_id = ? ORDER BY rel_path ASC",
                (checkpoint_id,),
            ).fetchall()

            conflicts: list[dict[str, Any]] = []
            plan: list[dict[str, Any]] = []
            for e in entries:
                rel = e["rel_path"]
                target = (ws / rel).resolve(strict=False)
                before = json.loads(e["before_json"])
                expected_after = json.loads(e["expected_after_json"])
                intended = json.loads(e["intended_after_json"]) if e["intended_after_json"] else None
                current = _file_state(target)
                # Crash reconciliation: PREPARED entry matching before or intended_after is resolvable
                if e["status"] == "PREPARED":
                    if _states_match(current, before):
                        pass
                    elif intended is not None and _states_match(current, intended):
                        pass
                    else:
                        conflicts.append({"path": rel, "reason": "crash_unknown_state", "current": current, "expected_after": expected_after})
                elif not _states_match(current, expected_after):
                    conflicts.append({"path": rel, "reason": "modified_outside_checkpoint", "current": current, "expected_after": expected_after})
                plan.append({
                    "rel_path": rel,
                    "target": target,
                    "before": before,
                    "current": current,
                    "backup_ref": e["backup_ref"],
                    "action": "noop" if _states_match(current, before) else ("delete" if not before["exists"] else ("mkdir" if before["type"] == "directory" else "restore_file")),
                })

            if dry_run:
                return {
                    "ok": len(conflicts) == 0,
                    "dry_run": True,
                    "checkpoint_id": checkpoint_id,
                    "conflicts": conflicts,
                    "plan": [{"path": p["rel_path"], "action": p["action"]} for p in plan],
                }

            if conflicts and not force:
                return {
                    "ok": False,
                    "error": "conflict",
                    "checkpoint_id": checkpoint_id,
                    "conflicts": conflicts,
                    "message": "Files were modified outside checkpoint journal; inspect conflicts or pass force=true",
                }

            conn.execute("UPDATE checkpoints SET state = 'RESTORING', updated_at = ? WHERE checkpoint_id = ?", (now, checkpoint_id))
            restored: list[dict[str, str]] = []
            failed: list[dict[str, str]] = []
            pre_force_backups: list[dict[str, str]] = []

            for p in plan:
                if p["action"] == "noop":
                    restored.append({"path": p["rel_path"], "action": "noop"})
                    continue
                target = p["target"]
                try:
                    # Save current state before force overwrite (within quota)
                    if force and p["current"]["type"] == "file":
                        ref, _ = self._save_raw_backup(target, p["current"]["sha256"])
                        pre_force_backups.append({"path": p["rel_path"], "backup_ref": ref})

                    if p["action"] == "delete":
                        if target.is_file():
                            target.unlink()
                        elif target.is_dir():
                            try:
                                target.rmdir()
                            except OSError:
                                pass
                    elif p["action"] == "mkdir":
                        target.mkdir(parents=True, exist_ok=True)
                    elif p["action"] == "restore_file":
                        b_ref = p["backup_ref"]
                        if not b_ref:
                            raise RuntimeError(f"Missing backup blob for {p['rel_path']}")
                        blob = self.blobs_dir / b_ref
                        if not blob.is_file():
                            raise RuntimeError(f"Backup blob missing on disk: {b_ref}")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        tmp = target.parent / f".cp_restore_{uuid.uuid4().hex}"
                        shutil.copy2(blob, tmp)
                        os.replace(tmp, target)

                    after_st = _file_state(target)
                    conn.execute(
                        "UPDATE checkpoint_entries SET expected_after_json = ?, status = 'RESTORED', updated_at = ? WHERE checkpoint_id = ? AND rel_path = ?",
                        (json.dumps(after_st, sort_keys=True), time.time(), checkpoint_id, p["rel_path"]),
                    )
                    restored.append({"path": p["rel_path"], "action": p["action"]})
                except Exception as exc:
                    failed.append({"path": p["rel_path"], "error": str(exc)})

            final_state = "PARTIAL" if failed else "SEALED"
            conn.execute("UPDATE checkpoints SET state = ?, updated_at = ? WHERE checkpoint_id = ?", (final_state, time.time(), checkpoint_id))
            receipt = {
                "ok": not failed,
                "checkpoint_id": checkpoint_id,
                "state": final_state,
                "restored": restored,
                "failed": failed,
                "conflicts_overridden": len(conflicts) if force else 0,
                "pre_force_backups": pre_force_backups,
            }
            if request_id:
                conn.execute(
                    "INSERT OR REPLACE INTO checkpoint_restore_receipts (checkpoint_id, request_id, status, receipt_json, created_at) VALUES (?, ?, ?, ?, ?)",
                    (checkpoint_id, request_id, final_state, json.dumps(receipt), time.time()),
                )
            return receipt
