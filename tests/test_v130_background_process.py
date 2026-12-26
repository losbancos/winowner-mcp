from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "mcp-gateway") not in sys.path:
    sys.path.insert(0, str(ROOT / "mcp-gateway"))

from runtime.background_process_manager import BackgroundProcessManager


def _wait_state(pm: BackgroundProcessManager, proc_id: str, states: set[str], principal: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        last = pm.read_output(process_id=proc_id, offset=0, principal_id=principal)
        if last["state"] in states:
            return last
        time.sleep(0.05)
    return last


def test_start_idempotency_conflict_and_principal_isolation(tmp_path: Path) -> None:
    pm = BackgroundProcessManager(db_path=tmp_path / "bg.db")
    try:
        r1 = pm.start(
            argv=[sys.executable, "-c", "import time; print('START_OK', flush=True); time.sleep(0.2)"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="req-1",
            principal_id="alice",
            authority_id="auth-a",
        )
        assert r1["ok"] is True
        pid = r1["process_id"]

        # Exact replay returns same process_id
        r2 = pm.start(
            argv=[sys.executable, "-c", "import time; print('START_OK', flush=True); time.sleep(0.2)"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="req-1",
            principal_id="alice",
            authority_id="auth-a",
        )
        assert r2["process_id"] == pid
        assert r2.get("idempotent_replay") is True

        # Same request_id with different argv -> conflict
        r3 = pm.start(
            argv=[sys.executable, "-c", "print('DIFF')"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="req-1",
            principal_id="alice",
            authority_id="auth-a",
        )
        assert r3["ok"] is False and r3["error"] == "idempotency_conflict"

        # Principal isolation: bob cannot read or stop alice's process
        with pytest.raises(PermissionError):
            pm.read_output(process_id=pid, offset=0, principal_id="bob")
        with pytest.raises(PermissionError):
            pm.stop(process_id=pid, principal_id="bob")
        assert pm.list_processes(principal_id="bob")["count"] == 0
        assert pm.list_processes(principal_id="alice")["count"] == 1

        # Wait finish & verify output
        out = _wait_state(pm, pid, {"exited", "stopped", "killed"}, "alice")
        assert "START_OK" in out["output"]
    finally:
        pm.shutdown()


def test_ring_buffer_truncation_and_instance_eviction(tmp_path: Path) -> None:
    pm = BackgroundProcessManager(
        db_path=tmp_path / "bg.db",
        job_buffer_bytes=8192,
        instance_buffer_bytes=12288,
    )
    try:
        # Flood > 24 KiB into an 8 KiB per-job ring buffer
        r1 = pm.start(
            argv=[sys.executable, "-c", "import sys; sys.stdout.write('A'*25000); sys.stdout.flush()"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="flood-1",
            principal_id="alice",
            authority_id="auth-a",
        )
        p1 = r1["process_id"]
        out1 = _wait_state(pm, p1, {"exited"}, "alice")
        assert out1["truncated_bytes"] > 0
        assert out1["base_offset"] > 0
        assert out1["next_offset"] >= 25000
        assert len(out1["output"].encode("utf-8")) <= 8192

        # Second noisy job triggers eviction of finished job 1's buffer while retaining metadata
        r2 = pm.start(
            argv=[sys.executable, "-c", "import sys; sys.stdout.write('B'*10000); sys.stdout.flush()"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="flood-2",
            principal_id="alice",
            authority_id="auth-a",
        )
        p2 = r2["process_id"]
        _wait_state(pm, p2, {"exited"}, "alice")
        evicted_read = pm.read_output(process_id=p1, offset=0, principal_id="alice")
        assert evicted_read["log_status"] == "log_evicted"
        assert pm.list_processes(principal_id="alice")["count"] == 2
    finally:
        pm.shutdown()


def test_silent_process_survives_and_stdin_idempotency(tmp_path: Path) -> None:
    pm = BackgroundProcessManager(db_path=tmp_path / "bg.db")
    try:
        # Bare interactive shell blocked with stdin_mode='pipe'
        with pytest.raises(PermissionError):
            pm.start(
                argv=["powershell.exe"],
                cwd=str(tmp_path),
                workspace_root=str(tmp_path),
                request_id="shell-block",
                principal_id="alice",
                authority_id="auth-a",
                stdin_mode="pipe",
            )

        # Silent process using stdin pipe stays running even with zero output
        r = pm.start(
            argv=[sys.executable, "-c", "import sys; line=sys.stdin.readline(); print('GOT:' + line.strip(), flush=True)"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="pipe-1",
            principal_id="alice",
            authority_id="auth-a",
            stdin_mode="pipe",
        )
        pid = r["process_id"]
        time.sleep(0.6)
        poll = pm.read_output(process_id=pid, offset=0, principal_id="alice")
        assert poll["state"] == "running"

        s1 = pm.send_input(process_id=pid, input_id="in-1", data="ping\n", principal_id="alice", authority_id="auth-a")
        assert s1["ok"] is True and s1["status"] == "sent"
        s2 = pm.send_input(process_id=pid, input_id="in-1", data="ping\n", principal_id="alice", authority_id="auth-a")
        assert s2.get("idempotent_replay") is True
        s3 = pm.send_input(process_id=pid, input_id="in-1", data="other\n", principal_id="alice", authority_id="auth-a")
        assert s3["ok"] is False and s3["error"] == "idempotency_conflict"

        out = _wait_state(pm, pid, {"exited"}, "alice")
        assert "GOT:ping" in out["output"]
    finally:
        pm.shutdown()


def test_revoke_and_estop_kill_running_jobs(tmp_path: Path) -> None:
    pm = BackgroundProcessManager(db_path=tmp_path / "bg.db")
    try:
        r1 = pm.start(
            argv=[sys.executable, "-c", "import time; time.sleep(60)"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="rev-1",
            principal_id="alice",
            authority_id="auth-revoke-me",
        )
        r2 = pm.start(
            argv=[sys.executable, "-c", "import time; time.sleep(60)"],
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            request_id="keep-1",
            principal_id="alice",
            authority_id="auth-keep",
        )
        killed = pm.revoke_authority("auth-revoke-me", reason="test_revoke")
        assert len(killed) == 1 and killed[0]["ok"] is True
        assert pm.read_output(process_id=r1["process_id"], offset=0, principal_id="alice")["state"] == "killed"
        assert pm.read_output(process_id=r2["process_id"], offset=0, principal_id="alice")["state"] == "running"

        # New start under revoked authority denied
        with pytest.raises(PermissionError):
            pm.start(
                argv=[sys.executable, "-c", "print('NO')"],
                cwd=str(tmp_path),
                workspace_root=str(tmp_path),
                request_id="rev-2",
                principal_id="alice",
                authority_id="auth-revoke-me",
            )

        # E-stop kills remaining running job
        est = pm.emergency_stop_all("test_estop")
        assert len(est) == 1 and est[0]["ok"] is True
        assert pm.read_output(process_id=r2["process_id"], offset=0, principal_id="alice")["state"] == "killed"
    finally:
        pm.shutdown()


@pytest.mark.skipif(os.name != "nt", reason="Real Windows Job Object crash test")
def test_real_windows_adapter_crash_kills_child_and_grandchild(tmp_path: Path) -> None:
    """REAL Windows TerminateProcess crash test (Spec §8).

    External harness stays OUTSIDE the Job Object, confirms parent + child + grandchild
    are alive via fresh marker files with (pid, create_time), then forcefully kills the
    simulated adapter process via TerminateProcess and asserts 0 survivors within 5s.
    """
    marker_file = tmp_path / "tree_markers.json"
    db_file = tmp_path / "crash_bg.db"

    grandchild_script = tmp_path / "grandchild.py"
    grandchild_script.write_text(
        "import json, os, pathlib, time\n"
        "import psutil\n"
        "m = pathlib.Path(r'" + str(marker_file) + "')\n"
        "p = psutil.Process(os.getpid())\n"
        "d = json.loads(m.read_text())\n"
        "d['grandchild'] = {'pid': os.getpid(), 'create_time': p.create_time()}\n"
        "m.write_text(json.dumps(d))\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    child_script = tmp_path / "child.py"
    child_script.write_text(
        "import json, os, pathlib, subprocess, sys, time\n"
        "import psutil\n"
        "m = pathlib.Path(r'" + str(marker_file) + "')\n"
        "p = psutil.Process(os.getpid())\n"
        "m.write_text(json.dumps({'child': {'pid': os.getpid(), 'create_time': p.create_time()}}))\n"
        "subprocess.Popen([sys.executable, r'" + str(grandchild_script) + "'])\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    adapter_script = tmp_path / "fake_adapter.py"
    adapter_script.write_text(
        "import sys, time\n"
        f"sys.path.insert(0, r'{ROOT}')\n"
        f"sys.path.insert(0, r'{ROOT / 'mcp-gateway'}')\n"
        "from runtime.background_process_manager import BackgroundProcessManager\n"
        f"pm = BackgroundProcessManager(db_path=r'{db_file}')\n"
        f"pm.start(argv=[sys.executable, r'{child_script}'], cwd=r'{tmp_path}', workspace_root=r'{tmp_path}', request_id='crash-tree', principal_id='alice', authority_id='auth-crash')\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )

    adapter_proc = subprocess.Popen([sys.executable, str(adapter_script)], cwd=str(tmp_path))
    try:
        # Wait for BOTH child and grandchild markers to be written
        deadline = time.monotonic() + 10.0
        markers = {}
        while time.monotonic() < deadline:
            if marker_file.is_file():
                try:
                    data = json.loads(marker_file.read_text(encoding="utf-8"))
                    if "child" in data and "grandchild" in data:
                        markers = data
                        break
                except Exception:
                    pass
            time.sleep(0.1)
        assert "child" in markers and "grandchild" in markers, f"Markers missing: {markers}"

        def _alive(info: dict) -> bool:
            pid, ct = int(info["pid"]), float(info["create_time"])
            try:
                p = psutil.Process(pid)
                return p.is_running() and abs(p.create_time() - ct) < 1.5
            except Exception:
                return False

        assert _alive(markers["child"]) and _alive(markers["grandchild"])

        # Forcefully terminate adapter (TerminateProcess — skips Python finally/shutdown!)
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.TerminateProcess(int(adapter_proc._handle), 99)
        adapter_proc.wait(timeout=5)

        # Assert 0 child/grandchild survivors within 5 seconds
        kill_deadline = time.monotonic() + 5.0
        survivors = []
        while time.monotonic() < kill_deadline:
            survivors = [name for name, info in markers.items() if _alive(info)]
            if not survivors:
                break
            time.sleep(0.1)
        assert not survivors, f"ZOMBIE SURVIVORS AFTER ADAPTER CRASH: {survivors} ({markers})"

        # New manager generation marks stale job 'interrupted' with 'log_lost' and does NOT replay
        pm2 = BackgroundProcessManager(db_path=db_file)
        try:
            items = pm2.list_processes(principal_id="alice")["processes"]
            assert len(items) == 1
            assert items[0]["state"] == "interrupted"
            assert items[0]["log_status"] == "log_lost"
        finally:
            pm2.shutdown()
    finally:
        if adapter_proc.poll() is None:
            adapter_proc.kill()
