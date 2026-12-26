"""Regression tests ensuring WinOwner MCP spawns child console tools headlessly (no window flash)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
CREATE_NO_WINDOW = 0x08000000

for _p in (ROOT, ROOT / "backend", ROOT / "mcp-gateway"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def _load_runner_module():
    spec = importlib.util.spec_from_file_location("run_winowner_mcp_test_mod", ROOT / "scripts" / "Run-WinOwnerMcp.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_subprocess_calls_pass_create_no_window_flags(tmp_path: Path) -> None:
    """Verify key headless subprocess helpers pass CREATE_NO_WINDOW on Windows."""
    if sys.platform != "win32":
        pytest.skip("Windows-only CREATE_NO_WINDOW test")

    # 1. runtime.process_runner.execute_powershell_tree
    from runtime import process_runner

    recorded_popen: list[dict] = []
    real_popen = subprocess.Popen

    def _spy_popen(*args, **kwargs):
        recorded_popen.append({"args": args, "kwargs": kwargs})
        return real_popen(*args, **kwargs)

    with patch.object(process_runner.subprocess, "Popen", side_effect=_spy_popen):
        res = process_runner.execute_powershell_tree("Write-Output 'SPY_OK'", cwd=tmp_path)
    assert res.exit_code == 0
    assert "SPY_OK" in res.stdout
    assert recorded_popen, "Expected execute_powershell_tree to call subprocess.Popen"
    assert "-NoLogo" in recorded_popen[0]["args"][0]
    assert recorded_popen[0]["kwargs"].get("creationflags", 0) & CREATE_NO_WINDOW
    assert recorded_popen[0]["kwargs"].get("stdin") == subprocess.DEVNULL
    si = recorded_popen[0]["kwargs"].get("startupinfo")
    assert si is not None and (si.dwFlags & subprocess.STARTF_USESHOWWINDOW) and si.wShowWindow == 0

    # 2. backend.exec_jobs.ExecutionJobManager._execute_sync
    import exec_jobs

    pol = MagicMock()
    pol.default_timeout_seconds = 10
    pol.max_timeout_seconds = 60
    pol.max_output_bytes = 4096
    pol.validate_command.return_value = tmp_path
    pol.authorize_tool.return_value = None
    pol.audit.log_event.return_value = None
    mgr = exec_jobs.ExecutionJobManager(policy=pol, jobs_dir=tmp_path / "jobs")

    recorded_ej: list[dict] = []

    def _spy_ej_popen(*args, **kwargs):
        recorded_ej.append(kwargs)
        return real_popen(*args, **kwargs)

    with patch.object(exec_jobs.subprocess, "Popen", side_effect=_spy_ej_popen):
        ej_res = mgr._execute_sync("powershell_execute", "powershell", "Write-Output 'EJ_OK'", str(tmp_path))
    assert ej_res["ok"] is True
    assert recorded_ej and (recorded_ej[0].get("creationflags", 0) & CREATE_NO_WINDOW)
    assert recorded_ej[0].get("stdin") == subprocess.DEVNULL

    # 3. backend.file_code_ops.FileCodeOperations._run_safe_git
    import file_code_ops

    fco = object.__new__(file_code_ops.FileCodeOperations)
    fco._build_sanitized_git_env = lambda: os.environ.copy()
    captured_git: list[dict] = []

    def _fake_git_run(*args, **kwargs):
        captured_git.append(kwargs)
        return subprocess.CompletedProcess(args[0], 0, stdout="", stderr="")

    with patch.object(file_code_ops.subprocess, "run", side_effect=_fake_git_run):
        fco._run_safe_git(tmp_path, ["status"])
    assert captured_git and (captured_git[0].get("creationflags", 0) & CREATE_NO_WINDOW)

    # 4. scripts.Run-WinOwnerMcp._detect_existing_tunnel_task
    runner_mod = _load_runner_module()
    captured_runner: list[dict] = []

    def _fake_runner_run(*args, **kwargs):
        captured_runner.append(kwargs)
        return subprocess.CompletedProcess(args[0], 1, stdout="", stderr="")

    with patch.object(runner_mod.subprocess, "run", side_effect=_fake_runner_run):
        assert runner_mod._detect_existing_tunnel_task(19999) is False
    assert captured_runner and (captured_runner[0].get("creationflags", 0) & CREATE_NO_WINDOW)


def test_real_pythonw_execute_powershell_tree_has_no_visible_window(tmp_path: Path) -> None:
    """Spawn a real pythonw.exe parent and verify execute_powershell_tree creates no visible window."""
    if sys.platform != "win32":
        pytest.skip("Windows-only pythonw.exe test")

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        pytest.skip("pythonw.exe not available next to sys.executable")

    out_json = tmp_path / "headless_result.json"
    driver = tmp_path / "driver_pythonw.py"
    driver.write_text(
        f"""
import ctypes, json, sys
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from runtime.process_runner import execute_powershell_tree

ps_cmd = (
    "$p = Get-Process -Id $PID; "
    "$hwnd = $p.MainWindowHandle.ToInt64(); "
    "$cw = (Add-Type -Name K32CW -Namespace T -PassThru -MemberDefinition '[DllImport(\\"kernel32.dll\\")] public static extern System.IntPtr GetConsoleWindow();')::GetConsoleWindow().ToInt64(); "
    "Write-Output ('HWND=' + $hwnd + ';CW=' + $cw + ';PID=' + $PID)"
)
res = execute_powershell_tree(ps_cmd, cwd={str(tmp_path)!r}, timeout_seconds=15.0)
Path({str(out_json)!r}).write_text(json.dumps({{
    "exit_code": res.exit_code,
    "stdout": res.stdout,
    "stderr": res.stderr,
    "parent_pid": res.parent_pid,
}}), encoding="utf-8")
""",
        encoding="utf-8",
    )

    proc = subprocess.Popen([str(pythonw), str(driver)], cwd=str(tmp_path))
    rc = proc.wait(timeout=25)
    assert rc == 0
    assert out_json.is_file(), "pythonw driver did not write output file"
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["exit_code"] == 0, data
    assert "HWND=0;" in data["stdout"], data
    assert "CW=0;" in data["stdout"], data
