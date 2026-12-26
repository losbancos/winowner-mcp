"""Background Process Manager with atomic Windows Job Objects, bounded ring buffers,
monotonic raw-byte cursors, atomic idempotency receipts, and revoke/E-stop enforcement.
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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from policy import redact_secrets
from runtime.win_job_object import WinJobProcess, spawn_in_job

# Spec §4.2 / §4.5 / §4.6 defaults
DEFAULT_MAX_RUNNING_JOBS = 5
DEFAULT_DEADLINE_SECONDS = 3600.0
DEFAULT_JOB_BUFFER_BYTES = 5 * 1024 * 1024
DEFAULT_INSTANCE_BUFFER_BYTES = 25 * 1024 * 1024
DEFAULT_READ_BYTES = 32 * 1024
MAX_READ_BYTES = 64 * 1024
MAX_STDIN_WRITE_BYTES = 8 * 1024
MAX_STDIN_QUEUE_BYTES = 32 * 1024
FINISHED_LOG_TTL_SECONDS = 3600.0
RECEIPT_RETENTION_EXTRA_SECONDS = 3600.0
MAX_RECEIPTS_PER_AUTHORITY = 1000

_BARE_INTERACTIVE_SHELLS = frozenset({
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe",
    "bash", "bash.exe", "sh", "sh.exe", "wsl", "wsl.exe",
})


def _payload_digest(obj: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


class _ByteRingBuffer:
    """Thread-safe bounded byte ring buffer with monotonic raw byte offsets."""

    def __init__(self, capacity: int) -> None:
        self.capacity = max(1, int(capacity))
        self._buf = bytearray()
        self.base_offset = 0
        self.next_offset = 0
        self.evicted = False
        self.evict_reason = ""

    def __len__(self) -> int:
        return len(self._buf)

    def append(self, chunk: bytes) -> int:
        """Append bytes; returns delta in retained buffer length (may be negative if trimmed)."""
        if not chunk:
            return 0
        old_len = len(self._buf)
        n = len(chunk)
        self.next_offset += n
        if n >= self.capacity:
            drop = n - self.capacity
            self._buf = bytearray(chunk[drop:])
            self.base_offset = self.next_offset - self.capacity
        else:
            overflow = (old_len + n) - self.capacity
            if overflow > 0:
                del self._buf[:overflow]
                self.base_offset += overflow
            self._buf.extend(chunk)
        return len(self._buf) - old_len

    def trim_front(self, bytes_to_drop: int) -> int:
        if bytes_to_drop <= 0 or not self._buf:
            return 0
        drop = min(len(self._buf), bytes_to_drop)
        del self._buf[:drop]
        self.base_offset += drop
        return drop

    def clear_evict(self, reason: str) -> int:
        freed = len(self._buf)
        self._buf.clear()
        self.base_offset = self.next_offset
        self.evicted = True
        self.evict_reason = reason
        return freed

    def read_from(self, offset: int, max_bytes: int) -> tuple[bytes, int, int, int, bool]:
        """Read from monotonic byte offset.

        Returns (raw_bytes, effective_base_offset, next_read_offset, truncated_bytes, has_more).
        Raises ValueError if offset > next_offset.
        """
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if offset > self.next_offset:
            raise ValueError(f"offset {offset} exceeds current log end {self.next_offset}")
        if offset < self.base_offset:
            truncated = self.base_offset - offset
            start_idx = 0
        else:
            truncated = 0
            start_idx = offset - self.base_offset
        available = len(self._buf) - start_idx
        take = min(available, max_bytes)
        data = bytes(self._buf[start_idx : start_idx + take])
        new_next = self.base_offset + start_idx + take
        has_more = (start_idx + take) < len(self._buf)
        return data, self.base_offset, new_next, truncated, has_more


@dataclass
class _ManagedJob:
    process_id: str
    generation_id: str
    principal_id: str
    authority_id: str
    workspace_root: str
    cwd: str
    argv: list[str]
    stdin_mode: str
    created_at: float
    deadline_at: float
    authority_expires_at: float | None
    proc: WinJobProcess | None = None
    ring: _ByteRingBuffer = field(default_factory=lambda: _ByteRingBuffer(DEFAULT_JOB_BUFFER_BYTES))
    state: str = "starting"  # starting, running, stopping, exited, stopped, killed, interrupted, cleanup_failed
    exit_code: int | None = None
    termination_reason: str = ""
    finished_at: float | None = None
    log_status: str = "ok"  # ok, log_evicted, log_expired, log_lost
    stdin_queue_bytes: int = 0
    pid: int | None = None
    create_time: float = 0.0
    reader_thread: threading.Thread | None = None


class BackgroundProcessManager:
    """Single-owner background process manager tied to one adapter generation."""

    def __init__(
        self,
        *,
        db_path: Path | str,
        is_emergency_stop_fn: Callable[[], bool] | None = None,
        is_authority_valid_fn: Callable[[str], bool] | None = None,
        max_running_jobs: int = DEFAULT_MAX_RUNNING_JOBS,
        default_deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
        job_buffer_bytes: int = DEFAULT_JOB_BUFFER_BYTES,
        instance_buffer_bytes: int = DEFAULT_INSTANCE_BUFFER_BYTES,
        finished_log_ttl_seconds: float = FINISHED_LOG_TTL_SECONDS,
        max_receipts_per_authority: int = MAX_RECEIPTS_PER_AUTHORITY,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.generation_id = f"gen_{uuid.uuid4().hex[:12]}"
        self._is_emergency_stop = is_emergency_stop_fn or (lambda: False)
        self._is_authority_valid = is_authority_valid_fn or (lambda _auth: True)

        self.max_running_jobs = max(1, int(max_running_jobs))
        self.default_deadline_seconds = max(1.0, float(default_deadline_seconds))
        self.job_buffer_bytes = max(4096, int(job_buffer_bytes))
        self.instance_buffer_bytes = max(self.job_buffer_bytes, int(instance_buffer_bytes))
        self.finished_log_ttl_seconds = max(1.0, float(finished_log_ttl_seconds))
        self.max_receipts_per_authority = max(1, int(max_receipts_per_authority))

        self._lock = threading.RLock()
        self._jobs: dict[str, _ManagedJob] = {}
        self._total_buffer_bytes = 0
        self._revoked_authorities: set[str] = set()
        self._estop_active = False
        self._closed = False
        self._in_flight_starts = 0

        self._init_db()
        self._mark_stale_generations_interrupted()

        self._reaper_thread = threading.Thread(target=self._reaper_loop, name="bg-proc-reaper", daemon=True)
        self._reaper_thread.start()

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
                CREATE TABLE IF NOT EXISTS bg_processes (
                    process_id TEXT PRIMARY KEY,
                    generation_id TEXT NOT NULL,
                    principal_id TEXT NOT NULL,
                    authority_id TEXT NOT NULL,
                    workspace_root TEXT NOT NULL,
                    cwd TEXT NOT NULL,
                    argv_json TEXT NOT NULL,
                    stdin_mode TEXT NOT NULL,
                    pid INTEGER,
                    create_time REAL,
                    state TEXT NOT NULL,
                    exit_code INTEGER,
                    termination_reason TEXT NOT NULL DEFAULT '',
                    log_status TEXT NOT NULL DEFAULT 'ok',
                    created_at REAL NOT NULL,
                    deadline_at REAL NOT NULL,
                    authority_expires_at REAL,
                    finished_at REAL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bg_start_receipts (
                    principal_id TEXT NOT NULL,
                    authority_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    process_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    PRIMARY KEY (principal_id, authority_id, request_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bg_input_receipts (
                    process_id TEXT NOT NULL,
                    input_id TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    bytes_written INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    PRIMARY KEY (process_id, input_id)
                )
                """
            )

    def _mark_stale_generations_interrupted(self) -> None:
        now = time.time()
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE bg_processes
                SET state = 'interrupted',
                    termination_reason = CASE WHEN termination_reason = '' THEN 'adapter_restarted' ELSE termination_reason END,
                    log_status = 'log_lost',
                    finished_at = COALESCE(finished_at, ?)
                WHERE generation_id != ? AND state IN ('starting', 'running', 'stopping')
                """,
                (now, self.generation_id),
            )
            conn.execute(
                """
                UPDATE bg_processes
                SET log_status = 'log_lost'
                WHERE generation_id != ? AND log_status = 'ok'
                """,
                (self.generation_id,),
            )

    def _persist_job(self, job: _ManagedJob) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO bg_processes (
                    process_id, generation_id, principal_id, authority_id, workspace_root, cwd,
                    argv_json, stdin_mode, pid, create_time, state, exit_code, termination_reason,
                    log_status, created_at, deadline_at, authority_expires_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(process_id) DO UPDATE SET
                    pid = excluded.pid,
                    create_time = excluded.create_time,
                    state = excluded.state,
                    exit_code = excluded.exit_code,
                    termination_reason = excluded.termination_reason,
                    log_status = excluded.log_status,
                    finished_at = excluded.finished_at
                """,
                (
                    job.process_id, job.generation_id, job.principal_id, job.authority_id,
                    job.workspace_root, job.cwd, json.dumps(job.argv), job.stdin_mode,
                    job.pid, job.create_time, job.state, job.exit_code, job.termination_reason,
                    job.log_status, job.created_at, job.deadline_at, job.authority_expires_at,
                    job.finished_at,
                ),
            )

    def _safe_env(self) -> dict[str, str]:
        safe_names = (
            "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "PATH", "PATHEXT",
            "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
        )
        env = {k: os.environ[k] for k in safe_names if k in os.environ}
        env["PYTHONNOUSERSITE"] = "1"
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        env["GIT_TERMINAL_PROMPT"] = "0"
        return env

    def _enforce_instance_buffer_quota_locked(self, needed: int) -> None:
        if self._total_buffer_bytes + needed <= self.instance_buffer_bytes:
            return
        # Evict oldest finished jobs first while retaining metadata & dedup receipts.
        finished = sorted(
            (
                j for j in self._jobs.values()
                if j.state not in ("starting", "running", "stopping") and len(j.ring) > 0
            ),
            key=lambda j: j.finished_at or j.created_at,
        )
        for fj in finished:
            if self._total_buffer_bytes + needed <= self.instance_buffer_bytes:
                break
            freed = fj.ring.clear_evict("instance_buffer_quota")
            fj.log_status = "log_evicted"
            self._total_buffer_bytes = max(0, self._total_buffer_bytes - freed)
            self._persist_job(fj)

    def _reader_loop(self, job: _ManagedJob) -> None:
        proc = job.proc
        if proc is None:
            return
        try:
            while True:
                chunk = proc.read_output_chunk(8192)
                if not chunk:
                    break
                with self._lock:
                    self._enforce_instance_buffer_quota_locked(len(chunk))
                    if self._total_buffer_bytes + len(chunk) > self.instance_buffer_bytes:
                        # Still cap instance total even when all active jobs are noisy
                        overflow = (self._total_buffer_bytes + len(chunk)) - self.instance_buffer_bytes
                        freed = job.ring.trim_front(overflow)
                        self._total_buffer_bytes = max(0, self._total_buffer_bytes - freed)
                    delta = job.ring.append(chunk)
                    self._total_buffer_bytes = max(0, self._total_buffer_bytes + delta)
        finally:
            code = proc.poll_exit_code()
            with self._lock:
                if code is None and proc.active_process_count() == 0:
                    code = proc.poll_exit_code()
                if job.state in ("starting", "running"):
                    job.exit_code = code
                    job.state = "exited"
                    job.termination_reason = job.termination_reason or "process_exited"
                    job.finished_at = time.time()
                    self._persist_job(job)
                elif job.state == "stopping" and proc.active_process_count() == 0:
                    job.exit_code = code
                    job.state = "stopped" if not job.termination_reason.startswith(("revoked", "emergency", "deadline")) else "killed"
                    job.finished_at = time.time()
                    self._persist_job(job)
                # Ensure handle closed promptly once exited and no active children remain
                if job.state not in ("starting", "running", "stopping") and proc.active_process_count() == 0:
                    proc.close()

    def _resolve_executable(self, argv: list[str], cwd: str) -> list[str]:
        exe = str(argv[0]).strip()
        if not exe:
            raise ValueError("argv[0] must not be empty")
        if os.path.isabs(exe) or os.sep in exe or "/" in exe:
            cand = Path(exe) if os.path.isabs(exe) else (Path(cwd) / exe)
            if not cand.is_file():
                raise ValueError(f"Executable not found: {exe}")
            return [str(cand.resolve())] + [str(a) for a in argv[1:]]
        found = shutil.which(exe)
        if not found:
            raise ValueError(f"Executable not found on PATH: {exe}")
        return [str(Path(found).resolve())] + [str(a) for a in argv[1:]]

    def start(
        self,
        *,
        argv: list[str],
        cwd: str,
        workspace_root: str,
        request_id: str,
        principal_id: str,
        authority_id: str,
        authority_expires_at: float | None = None,
        stdin_mode: str = "closed",
        timeout_seconds: float | None = None,
        policy_max_seconds: float | None = None,
    ) -> dict[str, Any]:
        if not request_id or len(request_id) > 128:
            raise ValueError("request_id is required (1..128 chars)")
        if stdin_mode not in ("closed", "pipe"):
            raise ValueError("stdin_mode must be 'closed' or 'pipe'")
        if not argv or not isinstance(argv, list):
            raise ValueError("argv must be a non-empty list")

        # Block bare interactive shell/REPL when stdin_mode="pipe" (Spec §4.5)
        exe_base = Path(str(argv[0])).name.casefold()
        if stdin_mode == "pipe" and exe_base in _BARE_INTERACTIVE_SHELLS:
            # Allow non-interactive invocations (-c / /c / -Command) only? No: reject bare shells in pipe mode
            if len(argv) == 1 or all(a.startswith("-") and a.lower() in ("-i", "-interactive", "-noexit") for a in argv[1:]):
                raise PermissionError(f"Interactive shell '{exe_base}' is not permitted with stdin_mode='pipe'")

        now = time.time()
        if authority_expires_at is not None and authority_expires_at <= now:
            raise PermissionError("Execution authority has expired")

        if self._is_emergency_stop():
            raise PermissionError("Emergency Stop is active")

        resolved_argv = self._resolve_executable([str(a) for a in argv], cwd)
        req_payload = {
            "argv": resolved_argv,
            "cwd": str(Path(cwd).resolve()),
            "workspace_root": str(Path(workspace_root).resolve()),
            "stdin_mode": stdin_mode,
            "timeout_seconds": timeout_seconds,
        }
        digest = _payload_digest(req_payload)
        receipt_exp = (authority_expires_at if authority_expires_at is not None else (now + self.default_deadline_seconds)) + RECEIPT_RETENTION_EXTRA_SECONDS

        with self._lock:
            if self._closed or self._estop_active or self._is_emergency_stop():
                raise PermissionError("Emergency Stop is active or manager is shutting down")
            if authority_id in self._revoked_authorities or not self._is_authority_valid(authority_id):
                raise PermissionError("Execution authority is revoked or invalid")

            # Prune expired receipts first
            with self._conn() as conn:
                conn.execute("DELETE FROM bg_start_receipts WHERE expires_at < ?", (now,))
                existing = conn.execute(
                    "SELECT payload_digest, process_id, state, response_json FROM bg_start_receipts WHERE principal_id = ? AND authority_id = ? AND request_id = ?",
                    (principal_id, authority_id, request_id),
                ).fetchone()
                if existing is not None:
                    if existing["payload_digest"] != digest:
                        return {
                            "ok": False,
                            "error": "idempotency_conflict",
                            "message": f"request_id '{request_id}' already used with different parameters",
                        }
                    saved = json.loads(existing["response_json"])
                    saved["idempotent_replay"] = True
                    return saved

                # Enforce receipt quota per authority (never evict active receipts!)
                cnt = conn.execute(
                    "SELECT COUNT(*) AS n FROM bg_start_receipts WHERE principal_id = ? AND authority_id = ?",
                    (principal_id, authority_id),
                ).fetchone()["n"]
                if int(cnt) >= self.max_receipts_per_authority:
                    raise PermissionError("Receipt quota exceeded for this authority")

            # Enforce running job quota
            running_count = sum(1 for j in self._jobs.values() if j.state in ("starting", "running", "stopping"))
            if running_count >= self.max_running_jobs:
                raise PermissionError(f"Maximum concurrent background jobs ({self.max_running_jobs}) reached")

            # Compute authoritative deadline clamped to policy and parent authority
            req_dur = float(timeout_seconds) if timeout_seconds is not None else self.default_deadline_seconds
            caps = [req_dur, self.default_deadline_seconds]
            if policy_max_seconds is not None:
                caps.append(float(policy_max_seconds))
            if authority_expires_at is not None:
                caps.append(max(1.0, authority_expires_at - now))
            eff_dur = max(1.0, min(caps))
            deadline_at = now + eff_dur

            proc_id = f"proc_{uuid.uuid4().hex[:16]}"
            reserved_resp = {
                "ok": True,
                "process_id": proc_id,
                "generation_id": self.generation_id,
                "state": "starting",
                "stream": "combined",
                "stdin_mode": stdin_mode,
                "deadline_at": deadline_at,
                "idempotency_expires_at": receipt_exp,
                "base_offset": 0,
                "next_offset": 0,
            }
            with self._conn() as conn:
                conn.execute(
                    """
                    INSERT INTO bg_start_receipts (
                        principal_id, authority_id, request_id, payload_digest,
                        process_id, state, response_json, created_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (principal_id, authority_id, request_id, digest, proc_id, "starting", json.dumps(reserved_resp), now, receipt_exp),
                )

            job = _ManagedJob(
                process_id=proc_id,
                generation_id=self.generation_id,
                principal_id=principal_id,
                authority_id=authority_id,
                workspace_root=req_payload["workspace_root"],
                cwd=req_payload["cwd"],
                argv=resolved_argv,
                stdin_mode=stdin_mode,
                created_at=now,
                deadline_at=deadline_at,
                authority_expires_at=authority_expires_at,
                ring=_ByteRingBuffer(self.job_buffer_bytes),
                state="starting",
            )
            self._jobs[proc_id] = job
            self._persist_job(job)
            self._in_flight_starts += 1

        try:
            win_proc = spawn_in_job(
                resolved_argv,
                cwd=req_payload["cwd"],
                env=self._safe_env(),
                stdin_pipe=(stdin_mode == "pipe"),
            )
        except Exception as exc:
            with self._lock:
                self._in_flight_starts = max(0, self._in_flight_starts - 1)
                job.state = "interrupted"
                job.termination_reason = f"spawn_failed: {exc}"
                job.finished_at = time.time()
                self._persist_job(job)
                fail_resp = {"ok": False, "process_id": proc_id, "state": "interrupted", "error": str(exc)}
                with self._conn() as conn:
                    conn.execute(
                        "UPDATE bg_start_receipts SET state = 'failed', response_json = ? WHERE principal_id = ? AND authority_id = ? AND request_id = ?",
                        (json.dumps(fail_resp), principal_id, authority_id, request_id),
                    )
            raise

        with self._lock:
            self._in_flight_starts = max(0, self._in_flight_starts - 1)
            job.proc = win_proc
            job.pid = win_proc.pid
            job.create_time = win_proc.create_time
            job.state = "running"

            # Re-check revoke / E-stop race right after spawn!
            revoked_race = (
                self._estop_active
                or self._is_emergency_stop()
                or authority_id in self._revoked_authorities
                or not self._is_authority_valid(authority_id)
            )
            if revoked_race:
                self._terminate_job_locked(job, reason="revoked_during_start", grace_seconds=0.0)
                final_resp = {
                    "ok": False,
                    "process_id": proc_id,
                    "generation_id": self.generation_id,
                    "state": job.state,
                    "termination_reason": job.termination_reason,
                    "error": "Authority revoked or Emergency Stop activated during start",
                    "idempotency_expires_at": receipt_exp,
                }
            else:
                self._persist_job(job)
                t = threading.Thread(target=self._reader_loop, args=(job,), name=f"bg-reader-{proc_id}", daemon=True)
                job.reader_thread = t
                t.start()
                final_resp = {
                    "ok": True,
                    "process_id": proc_id,
                    "generation_id": self.generation_id,
                    "state": job.state,
                    "stream": "combined",
                    "stdin_mode": stdin_mode,
                    "pid": job.pid,
                    "deadline_at": deadline_at,
                    "idempotency_expires_at": receipt_exp,
                    "base_offset": 0,
                    "next_offset": 0,
                }
            with self._conn() as conn:
                conn.execute(
                    "UPDATE bg_start_receipts SET state = ?, response_json = ? WHERE principal_id = ? AND authority_id = ? AND request_id = ?",
                    (job.state, json.dumps(final_resp), principal_id, authority_id, request_id),
                )
            return final_resp

    def _require_accessible_job(self, process_id: str, principal_id: str, is_owner: bool = False) -> _ManagedJob | dict[str, Any]:
        job = self._jobs.get(process_id)
        if job is not None:
            if not is_owner and job.principal_id != principal_id:
                raise PermissionError(f"Access denied to process '{process_id}'")
            return job
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM bg_processes WHERE process_id = ?", (process_id,)).fetchone()
        if row is None:
            raise KeyError(f"Process '{process_id}' not found")
        if not is_owner and row["principal_id"] != principal_id:
            raise PermissionError(f"Access denied to process '{process_id}'")
        return dict(row)

    def list_processes(
        self,
        *,
        principal_id: str,
        is_owner: bool = False,
        limit: int = 20,
        cursor: int = 0,
    ) -> dict[str, Any]:
        lim = max(1, min(100, int(limit)))
        off = max(0, int(cursor))
        with self._conn() as conn:
            if is_owner:
                rows = conn.execute(
                    "SELECT * FROM bg_processes ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (lim + 1, off),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM bg_processes WHERE principal_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (principal_id, lim + 1, off),
                ).fetchall()
        has_more = len(rows) > lim
        items = []
        for r in rows[:lim]:
            mem = self._jobs.get(r["process_id"])
            items.append({
                "process_id": r["process_id"],
                "generation_id": r["generation_id"],
                "state": mem.state if mem else r["state"],
                "exit_code": mem.exit_code if mem else r["exit_code"],
                "termination_reason": mem.termination_reason if mem else r["termination_reason"],
                "log_status": mem.log_status if mem else r["log_status"],
                "workspace_root": r["workspace_root"],
                "cwd": r["cwd"],
                "stdin_mode": r["stdin_mode"],
                "created_at": r["created_at"],
                "deadline_at": r["deadline_at"],
            })
        return {
            "ok": True,
            "generation_id": self.generation_id,
            "processes": items,
            "count": len(items),
            "next_cursor": (off + len(items)) if has_more else None,
            "has_more": has_more,
        }

    def read_output(
        self,
        *,
        process_id: str,
        offset: int,
        max_bytes: int = DEFAULT_READ_BYTES,
        principal_id: str,
        is_owner: bool = False,
    ) -> dict[str, Any]:
        lim = max(1, min(MAX_READ_BYTES, int(max_bytes)))
        with self._lock:
            target = self._require_accessible_job(process_id, principal_id, is_owner=is_owner)
            if isinstance(target, dict):
                return {
                    "ok": True,
                    "process_id": target["process_id"],
                    "generation_id": target["generation_id"],
                    "state": target["state"],
                    "exit_code": target["exit_code"],
                    "termination_reason": target["termination_reason"],
                    "stream": "combined",
                    "log_status": target["log_status"] or "log_lost",
                    "base_offset": 0,
                    "next_offset": 0,
                    "truncated_bytes": 0,
                    "has_more": False,
                    "output": "",
                    "encoding": "utf-8",
                }
            job = target
            raw, base_off, next_off, truncated, has_more = job.ring.read_from(int(offset), lim)
            text = redact_secrets(raw.decode("utf-8", errors="replace"))
            return {
                "ok": True,
                "process_id": job.process_id,
                "generation_id": job.generation_id,
                "state": job.state,
                "exit_code": job.exit_code,
                "termination_reason": job.termination_reason,
                "stream": "combined",
                "log_status": job.log_status,
                "base_offset": base_off,
                "next_offset": next_off,
                "truncated_bytes": truncated,
                "has_more": has_more,
                "output": text,
                "encoding": "utf-8",
            }

    def send_input(
        self,
        *,
        process_id: str,
        input_id: str,
        data: str,
        principal_id: str,
        authority_id: str,
        is_owner: bool = False,
    ) -> dict[str, Any]:
        if not input_id or len(input_id) > 128:
            raise ValueError("input_id is required (1..128 chars)")
        raw = data.encode("utf-8")
        if len(raw) > MAX_STDIN_WRITE_BYTES:
            raise ValueError(f"stdin payload exceeds {MAX_STDIN_WRITE_BYTES} bytes")
        if self._is_emergency_stop() or self._estop_active:
            raise PermissionError("Emergency Stop is active")
        if authority_id in self._revoked_authorities or not self._is_authority_valid(authority_id):
            raise PermissionError("Execution authority is revoked or invalid")

        digest = _payload_digest({"data": data})
        now = time.time()

        with self._lock:
            target = self._require_accessible_job(process_id, principal_id, is_owner=is_owner)
            if isinstance(target, dict):
                raise RuntimeError(f"Process '{process_id}' is not active in this adapter generation ({target['state']})")
            job = target
            if job.stdin_mode != "pipe" or job.proc is None:
                raise PermissionError("Process was not started with stdin_mode='pipe'")
            if job.authority_expires_at is not None and now >= job.authority_expires_at:
                raise PermissionError("Process authority has expired")

            with self._conn() as conn:
                existing = conn.execute(
                    "SELECT payload_digest, status, bytes_written FROM bg_input_receipts WHERE process_id = ? AND input_id = ?",
                    (process_id, input_id),
                ).fetchone()
                if existing is not None:
                    if existing["payload_digest"] != digest:
                        return {
                            "ok": False,
                            "error": "idempotency_conflict",
                            "message": f"input_id '{input_id}' already used with different data",
                        }
                    return {
                        "ok": existing["status"] == "sent",
                        "process_id": process_id,
                        "input_id": input_id,
                        "status": existing["status"],
                        "bytes_written": existing["bytes_written"],
                        "idempotent_replay": True,
                    }

                if job.state != "running":
                    raise RuntimeError(f"Cannot send input when process state is '{job.state}'")
                if job.stdin_queue_bytes + len(raw) > MAX_STDIN_QUEUE_BYTES:
                    raise RuntimeError("stdin queue quota exceeded (busy)")

                exp = (job.authority_expires_at or (now + self.default_deadline_seconds)) + RECEIPT_RETENTION_EXTRA_SECONDS
                conn.execute(
                    """
                    INSERT INTO bg_input_receipts (process_id, input_id, payload_digest, status, bytes_written, created_at, expires_at)
                    VALUES (?, ?, ?, 'unknown', 0, ?, ?)
                    """,
                    (process_id, input_id, digest, now, exp),
                )
                job.stdin_queue_bytes += len(raw)

            try:
                written = job.proc.write_stdin(raw)
                status = "sent"
            except Exception as exc:
                with self._lock:
                    job.stdin_queue_bytes = max(0, job.stdin_queue_bytes - len(raw))
                return {
                    "ok": False,
                    "process_id": process_id,
                    "input_id": input_id,
                    "status": "unknown",
                    "error": f"stdin write uncertain: {exc}",
                }

            with self._lock:
                job.stdin_queue_bytes = max(0, job.stdin_queue_bytes - len(raw))
                with self._conn() as conn:
                    conn.execute(
                        "UPDATE bg_input_receipts SET status = ?, bytes_written = ? WHERE process_id = ? AND input_id = ?",
                        (status, written, process_id, input_id),
                    )
            return {
                "ok": True,
                "process_id": process_id,
                "input_id": input_id,
                "status": status,
                "bytes_written": written,
            }

    def _terminate_job_locked(self, job: _ManagedJob, *, reason: str, grace_seconds: float = 0.0) -> dict[str, Any]:
        if job.state in ("exited", "stopped", "killed", "interrupted"):
            return {
                "ok": True,
                "process_id": job.process_id,
                "state": job.state,
                "exit_code": job.exit_code,
                "termination_reason": job.termination_reason,
                "already_stopped": True,
            }
        job.state = "stopping"
        job.termination_reason = reason
        self._persist_job(job)

        clean = True
        remaining = 0
        if job.proc is not None:
            clean, remaining = job.proc.terminate_and_wait(grace_seconds=grace_seconds, timeout_seconds=5.0)
            job.exit_code = job.proc.poll_exit_code()
            if clean:
                job.proc.close()

        job.finished_at = time.time()
        if clean:
            job.state = "killed" if reason.startswith(("revoked", "emergency", "deadline")) else "stopped"
        else:
            job.state = "cleanup_failed"
        self._persist_job(job)
        return {
            "ok": clean,
            "process_id": job.process_id,
            "state": job.state,
            "exit_code": job.exit_code,
            "termination_reason": job.termination_reason,
            "remaining_active_processes": remaining,
        }

    def stop(self, *, process_id: str, principal_id: str, is_owner: bool = False) -> dict[str, Any]:
        with self._lock:
            target = self._require_accessible_job(process_id, principal_id, is_owner=is_owner)
            if isinstance(target, dict):
                return {
                    "ok": True,
                    "process_id": target["process_id"],
                    "state": target["state"],
                    "exit_code": target["exit_code"],
                    "termination_reason": target["termination_reason"],
                    "already_stopped": True,
                }
            return self._terminate_job_locked(target, reason="stopped_by_caller", grace_seconds=0.25)

    def revoke_authority(self, authority_id: str, reason: str = "revoked_by_owner") -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        with self._lock:
            self._revoked_authorities.add(authority_id)
            targets = [
                j for j in self._jobs.values()
                if j.authority_id == authority_id and j.state in ("starting", "running", "stopping")
            ]
            for j in targets:
                results.append(self._terminate_job_locked(j, reason=f"revoked:{reason}", grace_seconds=0.0))
        return results

    def emergency_stop_all(self, reason: str = "emergency_stop") -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        with self._lock:
            self._estop_active = True
            targets = [
                j for j in self._jobs.values()
                if j.state in ("starting", "running", "stopping")
            ]
            for j in targets:
                results.append(self._terminate_job_locked(j, reason=f"emergency_stop:{reason}", grace_seconds=0.0))
        return results

    def reset_emergency_stop(self) -> None:
        with self._lock:
            self._estop_active = False

    def _reaper_loop(self) -> None:
        while not self._closed:
            time.sleep(0.5)
            now = time.time()
            with self._lock:
                estop = self._is_emergency_stop()
                if estop and not self._estop_active:
                    self._estop_active = True
                for job in list(self._jobs.values()):
                    if job.state in ("starting", "running"):
                        if self._estop_active:
                            self._terminate_job_locked(job, reason="emergency_stop", grace_seconds=0.0)
                        elif now >= job.deadline_at:
                            self._terminate_job_locked(job, reason="deadline_exceeded", grace_seconds=0.0)
                        elif not self._is_authority_valid(job.authority_id):
                            self._terminate_job_locked(job, reason="revoked_authority_expired", grace_seconds=0.0)
                    elif job.finished_at is not None and job.log_status == "ok":
                        if (now - job.finished_at) >= self.finished_log_ttl_seconds:
                            freed = job.ring.clear_evict("finished_ttl_expired")
                            job.log_status = "log_expired"
                            self._total_buffer_bytes = max(0, self._total_buffer_bytes - freed)
                            self._persist_job(job)

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for job in list(self._jobs.values()):
                if job.state in ("starting", "running", "stopping"):
                    self._terminate_job_locked(job, reason="adapter_shutdown", grace_seconds=0.0)
                elif job.proc is not None:
                    job.proc.close()
