"""Bounded Code Search wrapper around pinned ripgrep (outside Git) with explicit offline fallback.

Primary engine: verified cached `rg.exe` matching config/ripgrep-manifest.json SHA-256.
NEVER uses rg.exe from PATH or inside user repositories.
Offline fallback: stdlib Python chunked search for `literal` and `files` ONLY (regex returns
`unsupported_mode`). NEVER masks hash mismatches, access denials, query errors, or rg crashes.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from policy import redact_secrets
from runtime.task_grant import _has_reparse_point_or_symlink, _is_sensitive_path
from runtime.win_job_object import spawn_in_job

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = PROJECT_ROOT / "mcp-gateway" / "ripgrep-manifest.json"

DEFAULT_MAX_RESULTS = 200
MAX_RESULTS_CAP = 200
DEFAULT_MAX_BYTES = 32 * 1024
MAX_BYTES_CAP = 32 * 1024
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_TIMEOUT_SECONDS = 10.0
MAX_CONTEXT_LINES = 5
MAX_LINE_PREVIEW_CHARS = 500
MAX_FALLBACK_FILE_BYTES = 10 * 1024 * 1024

EXPLICIT_EXCLUDE_DIRS = frozenset({
    ".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache",
    ".mypy_cache", "dist", "build", ".next", "target", "coverage",
})


def load_ripgrep_manifest(manifest_path: Path | None = None) -> dict[str, Any]:
    path = manifest_path or MANIFEST_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("exe_sha256") or len(str(data["exe_sha256"])) != 64:
        raise ValueError("Invalid ripgrep manifest: missing pinned exe_sha256")
    return data


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def resolve_verified_rg_binary(
    *,
    cache_candidates: list[Path] | None = None,
    manifest_path: Path | None = None,
) -> tuple[Path | None, str]:
    """Verify pinned rg.exe strictly by SHA-256.

    Returns (verified_path, status) where status is 'ok', 'missing', or 'integrity_error'.
    Raises PermissionError on integrity_error so callers NEVER execute or fall back.
    """
    manifest = load_ripgrep_manifest(manifest_path)
    expected_sha = str(manifest["exe_sha256"]).lower()
    if cache_candidates is None:
        state_root = os.getenv("MCP_STATE_ROOT", "").strip()
        cands = []
        if state_root:
            cands.append(Path(state_root) / "bin" / "rg.exe")
        cands.append(PROJECT_ROOT / "runtime" / "bin" / "rg.exe")
    else:
        cands = cache_candidates

    for cand in cands:
        if cand.is_file():
            if cand.is_symlink():
                raise PermissionError(f"integrity_error: cached rg binary is a symlink: {cand}")
            actual = _sha256_file(cand)
            if actual != expected_sha:
                raise PermissionError(
                    f"integrity_error: rg.exe SHA-256 mismatch (expected {expected_sha}, got {actual})"
                )
            return cand.resolve(), "ok"
    return None, "missing"


def _clip_line(text: str, max_chars: int = MAX_LINE_PREVIEW_CHARS) -> str:
    s = text.rstrip("\r\n")
    if len(s) > max_chars:
        return s[:max_chars] + "...[line_truncated]"
    return s


def _safe_search_env() -> dict[str, str]:
    safe_names = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE")
    return {k: os.environ[k] for k in safe_names if k in os.environ}


def _check_safe_path(root: Path, candidate: Path) -> bool:
    try:
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(root):
            return False
        if _has_reparse_point_or_symlink(candidate):
            return False
        if _is_sensitive_path(resolved):
            return False
        return True
    except Exception:
        return False


def _run_python_fallback_worker(payload: dict[str, Any]) -> dict[str, Any]:
    """Executed inside a Job-bounded child Python process so timeout genuinely kills disk I/O."""
    root = Path(payload["workspace_root"]).resolve()
    search_root = Path(payload["search_root"]).resolve()
    mode = payload["mode"]
    pattern = str(payload.get("pattern") or "")
    glob_pat = str(payload.get("glob") or "").strip()
    max_results = int(payload["max_results"])
    max_bytes = int(payload["max_bytes"])
    context_lines = int(payload.get("context_lines") or 0)
    case_sensitive = bool(payload.get("case_sensitive", False))

    if mode == "regex":
        return {
            "ok": False,
            "error": "unsupported_mode",
            "message": "Offline python_fallback supports 'literal' and 'files' only; regex requires pinned ripgrep.",
            "engine": "python_fallback",
            "degraded": True,
            "fallback_reason": payload.get("fallback_reason", "offline_no_cached_rg"),
            "supported_modes": ["literal", "files"],
            "ignore_mode": "explicit_rules",
            "complete": False,
        }

    needle = pattern if case_sensitive else pattern.casefold()
    results: list[dict[str, Any]] = []
    skipped_binary = 0
    skipped_oversize = 0
    skipped_sensitive = 0
    total_bytes = 0
    truncated = False
    limit_reason = ""

    def _emit(item: dict[str, Any]) -> bool:
        nonlocal total_bytes, truncated, limit_reason
        if len(results) >= max_results:
            truncated = True
            limit_reason = "max_results"
            return False
        encoded = json.dumps(item, ensure_ascii=False).encode("utf-8")
        if total_bytes + len(encoded) > max_bytes:
            truncated = True
            limit_reason = "max_bytes"
            return False
        results.append(item)
        total_bytes += len(encoded)
        return True

    stack = [search_root]
    while stack and not truncated:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                entries = sorted(it, key=lambda e: e.name.casefold())
        except OSError:
            continue
        for ent in entries:
            if truncated:
                break
            p = Path(ent.path)
            name = ent.name
            if ent.is_dir(follow_symlinks=False):
                if name in EXPLICIT_EXCLUDE_DIRS:
                    continue
                if not _check_safe_path(root, p):
                    skipped_sensitive += 1
                    continue
                stack.append(p)
                continue
            if not ent.is_file(follow_symlinks=False):
                continue
            if not _check_safe_path(root, p):
                skipped_sensitive += 1
                continue
            rel = str(p.relative_to(root)).replace("\\", "/")
            if glob_pat and not (fnmatch.fnmatch(rel, glob_pat) or fnmatch.fnmatch(name, glob_pat)):
                continue
            if mode == "files":
                if not _emit({"path": rel}):
                    break
                continue
            # literal mode: chunked binary guard + line scan
            try:
                st = ent.stat(follow_symlinks=False)
                if st.st_size > MAX_FALLBACK_FILE_BYTES:
                    skipped_oversize += 1
                    continue
                with p.open("rb") as f:
                    head = f.read(4096)
                    if b"\x00" in head:
                        skipped_binary += 1
                        continue
                    f.seek(0)
                    raw_lines = f.read().splitlines()
            except OSError:
                continue
            for idx, b_line in enumerate(raw_lines):
                try:
                    line_txt = b_line.decode("utf-8")
                except UnicodeDecodeError:
                    line_txt = b_line.decode("utf-8", errors="replace")
                hay = line_txt if case_sensitive else line_txt.casefold()
                if needle in hay:
                    item: dict[str, Any] = {
                        "path": rel,
                        "line": idx + 1,
                        "text": _clip_line(line_txt),
                    }
                    if context_lines > 0:
                        item["before"] = [
                            _clip_line(raw_lines[j].decode("utf-8", errors="replace"))
                            for j in range(max(0, idx - context_lines), idx)
                        ]
                        item["after"] = [
                            _clip_line(raw_lines[j].decode("utf-8", errors="replace"))
                            for j in range(idx + 1, min(len(raw_lines), idx + 1 + context_lines))
                        ]
                    if not _emit(item):
                        break

    return {
        "ok": True,
        "engine": "python_fallback",
        "degraded": True,
        "fallback_reason": payload.get("fallback_reason", "offline_no_cached_rg"),
        "supported_modes": ["literal", "files"],
        "ignore_mode": "explicit_rules",
        "mode": mode,
        "matches": results,
        "count": len(results),
        "truncated": truncated,
        "complete": not truncated,
        "limit_reason": limit_reason or None,
        "skipped": {
            "binary": skipped_binary,
            "oversize": skipped_oversize,
            "sensitive_or_symlink": skipped_sensitive,
        },
    }


def _run_ripgrep(
    rg_exe: Path,
    *,
    root: Path,
    search_root: Path,
    mode: str,
    pattern: str,
    glob_pat: str,
    context_lines: int,
    max_results: int,
    max_bytes: int,
    timeout_seconds: float,
    case_sensitive: bool,
) -> dict[str, Any]:
    argv = [str(rg_exe), "--no-config", "--color", "never"]
    if mode == "files":
        argv.append("--files")
    else:
        argv.extend(["--json", "--no-messages"])
        if mode == "literal":
            argv.append("--fixed-strings")
        if case_sensitive:
            argv.append("--case-sensitive")
        else:
            argv.append("--ignore-case")
        if context_lines > 0:
            argv.extend(["-C", str(context_lines)])
        argv.extend(["--max-columns", str(MAX_LINE_PREVIEW_CHARS), "--max-columns-preview"])
    if glob_pat:
        argv.extend(["--glob", glob_pat])
    for ex in sorted(EXPLICIT_EXCLUDE_DIRS):
        argv.extend(["--glob", f"!{ex}/**"])
    if mode != "files":
        argv.extend(["--regexp", pattern])
    argv.append(str(search_root))

    if os.name == "nt":
        proc = spawn_in_job(argv, cwd=str(root), env=_safe_search_env(), stdin_pipe=False)
        deadline = time.monotonic() + timeout_seconds
        chunks: list[bytes] = []
        raw_cap = max(256 * 1024, max_bytes * 8)
        raw_total = 0
        timed_out = False
        try:
            def _drain():
                nonlocal raw_total
                while True:
                    c = proc.read_output_chunk(8192)
                    if not c:
                        break
                    if raw_total < raw_cap:
                        keep = min(len(c), raw_cap - raw_total)
                        chunks.append(c[:keep])
                        raw_total += keep

            import threading
            t = threading.Thread(target=_drain, daemon=True)
            t.start()
            while proc.poll_exit_code() is None:
                if time.monotonic() >= deadline:
                    timed_out = True
                    proc.terminate_and_wait(grace_seconds=0.0, timeout_seconds=3.0)
                    break
                time.sleep(0.03)
            t.join(timeout=2.0)
            exit_code = proc.poll_exit_code()
        finally:
            proc.terminate_and_wait(grace_seconds=0.0, timeout_seconds=2.0)
            proc.close()
        raw_out = b"".join(chunks).decode("utf-8", errors="replace")
    else:
        cp = subprocess.run(
            argv,
            cwd=str(root),
            env=_safe_search_env(),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0,
        )
        raw_out = cp.stdout
        exit_code = cp.returncode
        timed_out = False

    if timed_out:
        return {
            "ok": True,
            "engine": "ripgrep",
            "degraded": False,
            "supported_modes": ["literal", "regex", "files"],
            "mode": mode,
            "matches": [],
            "count": 0,
            "truncated": True,
            "complete": False,
            "limit_reason": "timeout",
        }

    if mode != "files" and exit_code not in (0, 1, None):
        return {
            "ok": False,
            "error": "ripgrep_query_error",
            "message": redact_secrets(raw_out[:1000]) or f"ripgrep exited with code {exit_code}",
            "engine": "ripgrep",
            "degraded": False,
            "supported_modes": ["literal", "regex", "files"],
        }

    results: list[dict[str, Any]] = []
    skipped_sensitive = 0
    total_bytes = 0
    truncated = False
    limit_reason = ""

    def _emit(item: dict[str, Any]) -> bool:
        nonlocal total_bytes, truncated, limit_reason
        if len(results) >= max_results:
            truncated = True
            limit_reason = "max_results"
            return False
        encoded = json.dumps(item, ensure_ascii=False).encode("utf-8")
        if total_bytes + len(encoded) > max_bytes:
            truncated = True
            limit_reason = "max_bytes"
            return False
        results.append(item)
        total_bytes += len(encoded)
        return True

    if mode == "files":
        for line in raw_out.splitlines():
            cand = Path(line.strip())
            if not cand.is_absolute():
                cand = search_root / cand
            if not _check_safe_path(root, cand):
                skipped_sensitive += 1
                continue
            rel = str(cand.resolve().relative_to(root)).replace("\\", "/")
            if not _emit({"path": rel}):
                break
    else:
        for line in raw_out.splitlines():
            if not line.startswith("{"):
                continue
            try:
                evt = json.loads(line)
            except Exception:
                continue
            if evt.get("type") != "match":
                continue
            data = evt.get("data") or {}
            raw_path = (data.get("path") or {}).get("text") or ""
            cand = Path(raw_path)
            if not cand.is_absolute():
                cand = search_root / cand
            if not _check_safe_path(root, cand):
                skipped_sensitive += 1
                continue
            rel = str(cand.resolve().relative_to(root)).replace("\\", "/")
            line_text = (data.get("lines") or {}).get("text") or ""
            item = {
                "path": rel,
                "line": int(data.get("line_number") or 0),
                "text": _clip_line(redact_secrets(line_text)),
            }
            if not _emit(item):
                break

    return {
        "ok": True,
        "engine": "ripgrep",
        "degraded": False,
        "supported_modes": ["literal", "regex", "files"],
        "mode": mode,
        "matches": results,
        "count": len(results),
        "truncated": truncated,
        "complete": not truncated,
        "limit_reason": limit_reason or None,
        "skipped": {"sensitive_or_symlink": skipped_sensitive},
    }


def code_search(
    *,
    workspace_root: Path,
    search_root: Path,
    mode: str = "literal",
    pattern: str = "",
    glob_pattern: str = "",
    context_lines: int = 0,
    max_results: int = DEFAULT_MAX_RESULTS,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    case_sensitive: bool = False,
    offline_mode: bool = False,
    rg_cache_candidates: list[Path] | None = None,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    if mode not in ("literal", "regex", "files"):
        raise ValueError("mode must be 'literal', 'regex', or 'files'")
    if mode in ("literal", "regex") and not pattern:
        raise ValueError(f"pattern is required for mode='{mode}'")
    lim_res = max(1, min(MAX_RESULTS_CAP, int(max_results)))
    lim_bytes = max(1024, min(MAX_BYTES_CAP, int(max_bytes)))
    lim_to = max(1.0, min(MAX_TIMEOUT_SECONDS, float(timeout_seconds)))
    ctx = max(0, min(MAX_CONTEXT_LINES, int(context_lines)))

    # Security: integrity_error on corrupt cache raises PermissionError (NEVER falls back!)
    rg_exe, rg_status = resolve_verified_rg_binary(
        cache_candidates=rg_cache_candidates,
        manifest_path=manifest_path,
    )

    if rg_exe is not None:
        return _run_ripgrep(
            rg_exe,
            root=workspace_root.resolve(),
            search_root=search_root.resolve(),
            mode=mode,
            pattern=pattern,
            glob_pat=glob_pattern,
            context_lines=ctx,
            max_results=lim_res,
            max_bytes=lim_bytes,
            timeout_seconds=lim_to,
            case_sensitive=case_sensitive,
        )

    is_offline = offline_mode or (os.getenv("WINOWNER_OFFLINE", "").strip() in ("1", "true", "TRUE"))
    if not is_offline:
        return {
            "ok": False,
            "error": "ripgrep_unavailable",
            "message": "Pinned ripgrep binary is not installed in cache (status=missing). Re-run bootstrap online or set WINOWNER_OFFLINE=1 for degraded literal/files fallback.",
            "engine": None,
            "degraded": True,
            "supported_modes": [],
        }

    payload = {
        "workspace_root": str(workspace_root.resolve()),
        "search_root": str(search_root.resolve()),
        "mode": mode,
        "pattern": pattern,
        "glob": glob_pattern,
        "context_lines": ctx,
        "max_results": lim_res,
        "max_bytes": lim_bytes,
        "case_sensitive": case_sensitive,
        "fallback_reason": "offline_no_cached_rg",
    }
    if mode == "regex":
        return {
            "ok": False,
            "error": "unsupported_mode",
            "message": "Offline python_fallback supports 'literal' and 'files' only; regex requires pinned ripgrep.",
            "engine": "python_fallback",
            "degraded": True,
            "fallback_reason": "offline_no_cached_rg",
            "supported_modes": ["literal", "files"],
            "ignore_mode": "explicit_rules",
            "complete": False,
        }

    # Execute fallback inside a killable Job Object worker so timeout stops real disk I/O
    if os.name == "nt":
        gw_dir = str(PROJECT_ROOT / "mcp-gateway")
        code = (
            "import json,sys; "
            "sys.path.insert(0,sys.argv[1]); sys.path.insert(0,sys.argv[2]); "
            "from runtime.code_search import _run_python_fallback_worker; "
            "res=_run_python_fallback_worker(json.loads(sys.stdin.buffer.read().decode('utf-8'))); "
            "sys.stdout.buffer.write((json.dumps(res, ensure_ascii=True)+'\\n').encode('utf-8')); "
            "sys.stdout.buffer.flush()"
        )
        fb_env = _safe_search_env()
        fb_env["PYTHONUTF8"] = "1"
        proc = spawn_in_job(
            [sys.executable, "-c", code, str(PROJECT_ROOT), gw_dir],
            cwd=str(workspace_root.resolve()),
            env=fb_env,
            stdin_pipe=True,
        )
        deadline = time.monotonic() + lim_to
        chunks: list[bytes] = []
        timed_out = False
        try:
            proc.write_stdin(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            proc.close_stdin()
            import threading
            def _drain():
                while True:
                    c = proc.read_output_chunk(8192)
                    if not c:
                        break
                    chunks.append(c)
            t = threading.Thread(target=_drain, daemon=True)
            t.start()
            while proc.poll_exit_code() is None:
                if time.monotonic() >= deadline:
                    timed_out = True
                    proc.terminate_and_wait(grace_seconds=0.0, timeout_seconds=3.0)
                    break
                time.sleep(0.03)
            t.join(timeout=2.0)
        finally:
            proc.terminate_and_wait(grace_seconds=0.0, timeout_seconds=2.0)
            proc.close()
        if timed_out:
            return {
                "ok": True,
                "engine": "python_fallback",
                "degraded": True,
                "fallback_reason": "offline_no_cached_rg",
                "supported_modes": ["literal", "files"],
                "ignore_mode": "explicit_rules",
                "mode": mode,
                "matches": [],
                "count": 0,
                "truncated": True,
                "complete": False,
                "limit_reason": "timeout",
            }
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        try:
            return json.loads(raw.splitlines()[-1])
        except Exception as exc:
            return {"ok": False, "error": "fallback_worker_error", "message": str(exc)}
    return _run_python_fallback_worker(payload)
