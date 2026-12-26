from __future__ import annotations

import hashlib
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "mcp-gateway") not in sys.path:
    sys.path.insert(0, str(ROOT / "mcp-gateway"))

from runtime.code_search import code_search, load_ripgrep_manifest


def _ensure_temp_verified_rg(cache_dir: Path) -> Path:
    manifest = load_ripgrep_manifest()
    exe_path = cache_dir / "rg.exe"
    if exe_path.is_file():
        if hashlib.sha256(exe_path.read_bytes()).hexdigest().lower() == manifest["exe_sha256"].lower():
            return exe_path
    zip_path = cache_dir / "rg.zip"
    urllib.request.urlretrieve(manifest["archive_url"], zip_path)
    assert hashlib.sha256(zip_path.read_bytes()).hexdigest().lower() == manifest["archive_sha256"].lower()
    with zipfile.ZipFile(zip_path, "r") as zf:
        data = zf.read(manifest["exe_relative_path"])
    assert hashlib.sha256(data).hexdigest().lower() == manifest["exe_sha256"].lower()
    exe_path.write_bytes(data)
    zip_path.unlink(missing_ok=True)
    return exe_path


def _seed_fixture(ws: Path) -> None:
    (ws / "dir có dấu").mkdir(parents=True, exist_ok=True)
    (ws / "dir có dấu" / "hello.py").write_bytes("def greet():\r\n    return 'xin chào thế giới'\r\n".encode("utf-8"))
    (ws / "minified.js").write_text("var x='" + ("a" * 2000) + "NEEDLE_TOKEN" + ("b" * 2000) + "';\n", encoding="utf-8")
    (ws / "many.txt").write_text("".join(f"MATCH_ROW_{i}\n" for i in range(260)), encoding="utf-8")
    (ws / ".env").write_text("OPENAI_API_KEY=MATCH_ROW_SECRET\n", encoding="utf-8")
    (ws / "secrets").mkdir(exist_ok=True)
    (ws / "secrets" / "k.txt").write_text("MATCH_ROW_SECRET_2\n", encoding="utf-8")


@pytest.mark.skipif(os.name != "nt", reason="Pinned Windows ripgrep test")
def test_ripgrep_search_modes_guards_and_caps(tmp_path: Path) -> None:
    cache = tmp_path / "rg_cache"
    cache.mkdir()
    rg_exe = _ensure_temp_verified_rg(cache)
    ws = tmp_path / "ws"
    ws.mkdir()
    _seed_fixture(ws)

    # Literal Unicode + spaces + diacritics
    lit = code_search(
        workspace_root=ws, search_root=ws, mode="literal", pattern="xin chào",
        rg_cache_candidates=[rg_exe],
    )
    assert lit["ok"] is True
    assert lit["engine"] == "ripgrep"
    assert lit["degraded"] is False
    assert lit["count"] == 1
    assert "dir có dấu/hello.py" in lit["matches"][0]["path"]

    # Regex + protected path exclusion (.env and secrets/ excluded!)
    reg = code_search(
        workspace_root=ws, search_root=ws, mode="regex", pattern=r"MATCH_ROW_(SECRET|0)",
        rg_cache_candidates=[rg_exe],
    )
    assert reg["ok"] is True
    assert reg["engine"] == "ripgrep"
    paths = [m["path"] for m in reg["matches"]]
    assert ".env" not in paths
    assert not any("secrets/" in p for p in paths)
    assert "many.txt" in paths

    # Files mode
    files = code_search(
        workspace_root=ws, search_root=ws, mode="files", glob_pattern="*.py",
        rg_cache_candidates=[rg_exe],
    )
    assert files["ok"] is True and files["count"] == 1

    # Global max_results cap (200)
    capped = code_search(
        workspace_root=ws, search_root=ws, mode="literal", pattern="MATCH_ROW_",
        max_results=200, rg_cache_candidates=[rg_exe],
    )
    assert capped["ok"] is True
    assert capped["count"] == 200
    assert capped["truncated"] is True
    assert capped["complete"] is False
    assert capped["limit_reason"] == "max_results"

    # Long minified line clipped
    mini = code_search(
        workspace_root=ws, search_root=ws, mode="literal", pattern="NEEDLE_TOKEN",
        rg_cache_candidates=[rg_exe],
    )
    assert mini["ok"] is True and mini["count"] == 1
    assert len(mini["matches"][0]["text"]) <= 540

    # Corrupt hash raises integrity_error and NEVER falls back
    bad_rg = cache / "bad_rg.exe"
    bad_rg.write_bytes(b"corrupted_binary")
    with pytest.raises(PermissionError, match="integrity_error"):
        code_search(
            workspace_root=ws, search_root=ws, mode="literal", pattern="xin chào",
            offline_mode=True, rg_cache_candidates=[bad_rg],
        )


def test_offline_python_fallback_modes_and_explicit_degradation(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    _seed_fixture(ws)
    missing = [tmp_path / "nonexistent" / "rg.exe"]

    # Online without rg returns explicit ripgrep_unavailable
    unavail = code_search(
        workspace_root=ws, search_root=ws, mode="literal", pattern="xin chào",
        offline_mode=False, rg_cache_candidates=missing,
    )
    assert unavail["ok"] is False and unavail["error"] == "ripgrep_unavailable"

    # Offline literal PASS with degraded flags
    lit = code_search(
        workspace_root=ws, search_root=ws, mode="literal", pattern="xin chào",
        offline_mode=True, rg_cache_candidates=missing,
    )
    assert lit["ok"] is True
    assert lit["engine"] == "python_fallback"
    assert lit["degraded"] is True
    assert lit["ignore_mode"] == "explicit_rules"
    assert lit["count"] == 1

    # Offline files PASS
    files = code_search(
        workspace_root=ws, search_root=ws, mode="files", glob_pattern="*.py",
        offline_mode=True, rg_cache_candidates=missing,
    )
    assert files["ok"] is True and files["engine"] == "python_fallback" and files["count"] == 1

    # Offline regex explicitly returns unsupported_mode
    reg = code_search(
        workspace_root=ws, search_root=ws, mode="regex", pattern=r"MATCH_\d+",
        offline_mode=True, rg_cache_candidates=missing,
    )
    assert reg["ok"] is False and reg["error"] == "unsupported_mode"
    assert reg["engine"] == "python_fallback"
    assert reg["supported_modes"] == ["literal", "files"]
