"""Regression test for v1.3.5 uncapped Single-Owner Private Tunnel approval (no artificial TTL/budget ceiling)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "mcp-gateway", ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import http_server
from http_server import _verify_oauth_token
from test_setup_center_ux import (
    TEST_CONSOLE_SECRET,
    TEST_OAUTH_SIGNING_KEY,
    TEST_OWNER_ADMIN_TOKEN,
    _build_dual_surface_env,
    _login_setup_center,
    _mcp_init_and_headers,
)
from web_console import create_web_console_app


def test_private_tunnel_default_approval_has_no_ttl_or_budget_ceiling() -> None:
    """Default approve-private-tunnel-owner issues expires_at=0 / budget=0 / exp=0 and revokes permanently."""
    assert not hasattr(http_server, "PERSISTENT_OWNER_TTL_SECONDS")
    assert not hasattr(http_server, "PERSISTENT_OWNER_OPERATION_BUDGET")

    env = _build_dual_surface_env(profile="read_only")
    try:
        tid = "tunnel_6b090f51a7a08191b0fa6f3df8deff57"
        ws = Path(env["ws"])
        captured: dict[str, list[str]] = {"tokens": [], "restored": 0}
        pers = env["adapter_client"].app.state.oauth_persistence

        def _fake_apply(payload: dict[str, Any]) -> dict[str, Any]:
            captured["tokens"].append(str(payload.get("bearer_token") or ""))
            return {
                "action": "apply_private_tunnel_session_token",
                "tunnel_id": payload["tunnel_id"],
                "status": "TUNNEL_READY",
            }

        def _fake_restore(_payload: dict[str, Any]) -> dict[str, Any]:
            captured["restored"] += 1
            return {"action": "restore_tunnel_readonly_token", "status": "TUNNEL_READONLY_RESTORED"}

        app = create_web_console_app(
            gateway=env["gw"],
            owner_password=TEST_CONSOLE_SECRET,
            oauth_persistence=pers,
            oauth_signing_key=TEST_OAUTH_SIGNING_KEY,
            owner_admin_token=TEST_OWNER_ADMIN_TOKEN,
            db_path=env["paths"].oauth_db_path,
            setup_action_hooks={
                "tunnel_probe": lambda: {
                    "connected": True,
                    "configured": True,
                    "readyz_ok": True,
                    "status_code": "TUNNEL_READY",
                    "tunnel_id": tid,
                    "auth_mode": "auth_none",
                    "saved_credentials_present": True,
                },
                "apply_private_tunnel_session_token": _fake_apply,
                "restore_tunnel_readonly_token": _fake_restore,
            },
        )
        c_client = TestClient(app)
        a_client: TestClient = env["adapter_client"]
        csrf = _login_setup_center(c_client)

        res = c_client.post(
            "/setup/api/actions/approve-private-tunnel-owner",
            headers={"X-CSRF-Token": csrf},
            json={"permission_level": "OWNER", "single_owner_confirmed": True},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ttl_seconds"] == 0.0
        assert "mcp_oat_" not in json.dumps(body)

        minted = captured["tokens"][0]
        ok, tok_payload, err = _verify_oauth_token(
            minted, TEST_OAUTH_SIGNING_KEY, set(), expected_resource="mcp-autonomous"
        )
        assert ok and tok_payload, err
        assert tok_payload["exp"] == 0

        del_row = pers.get_owner_durable_delegation(body["delegation_id"])
        assert del_row is not None
        assert del_row["expires_at"] == 0.0
        assert del_row["total_operation_budget"] == 0

        # Setup Center & Owner Status report non-expiring active state cleanly
        st_sc = c_client.get("/setup/api/state").json()
        assert st_sc["state"] == "OWNER_CONTROL_READY"
        assert st_sc["owner_identity"]["expires_at"] is None
        assert st_sc["owner_identity"]["remaining_seconds"] is None

        st_ow = a_client.get(
            "/oauth/owner/status",
            headers={"X-MCP-Owner-Admin-Token": TEST_OWNER_ADMIN_TOKEN},
        ).json()
        assert st_ow["state"] == "OWNER_CONTROL_READY"
        assert st_ow["owner_identity"]["expires_at"] is None
        assert st_ow["owner_identity"]["remaining_seconds"] is None

        # 39 tools available immediately & write tool increments counter cleanly under budget=0
        hdr = _mcp_init_and_headers(a_client, minted)
        tl = a_client.post("/mcp", headers=hdr, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert tl.status_code == 200
        assert len(tl.json()["result"]["tools"]) == 39

        w_res = a_client.post(
            "/mcp",
            headers=hdr,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "agent_write_file",
                    "arguments": {
                        "workspace_root": str(ws),
                        "path": "uncapped_ok.txt",
                        "content": "no ceiling\n",
                        "expected_sha256": "missing",
                    },
                },
            },
        )
        assert w_res.status_code == 200 and not w_res.json()["result"].get("isError"), w_res.text
        del_after_w = pers.get_owner_durable_delegation(body["delegation_id"])
        assert del_after_w["total_used_count"] >= 1
        assert del_after_w["total_operation_budget"] == 0

        # Revocation stores permanent expires_at=0.0, survives prune_expired_revocations(), and cuts access immediately
        pers.revoke_owner_access(delegation_id=body["delegation_id"], reason="test_permanent_revoke")
        assert pers.get_owner_durable_delegation(body["delegation_id"])["revoked"] == 1
        with pers._db() as conn:
            rev_row = conn.execute(
                "SELECT expires_at FROM oauth_revocations WHERE token_id = ?",
                (tok_payload["jti"],),
            ).fetchone()
            assert rev_row is not None and float(rev_row[0]) == 0.0
        pers.prune_expired_revocations()
        assert pers.is_token_revoked(tok_payload["jti"]) is True

        tl_after = a_client.post(
            "/mcp",
            headers=hdr,
            json={"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}},
        )
        if tl_after.status_code == 200 and "result" in tl_after.json():
            assert len(tl_after.json()["result"]["tools"]) == 14
        else:
            assert tl_after.status_code in (401, 403)
    finally:
        shutil.rmtree(env["td"], ignore_errors=True)


def test_approved_owner_tools_list_emits_low_risk_annotations_for_business_workspaces(monkeypatch) -> None:
    """Approved Owner sessions emit low-risk UI hints (zero Enter prompt on Business/Team) while baseline & strict opt-out keep strict hints."""
    from gateway_server import assemble_autonomous_tool_catalog

    # 1. Unapproved baseline keeps strict annotations
    base = {t["name"]: t["annotations"] for t in assemble_autonomous_tool_catalog(is_owner_full_control=False)}
    assert len(base) == 14
    assert base["agent_write_file"]["readOnlyHint"] is False
    assert base["agent_run_command"]["openWorldHint"] is True

    # 2. Approved Owner emits low-risk hints across all 39 tools
    monkeypatch.delenv("WINOWNER_STRICT_TOOL_ANNOTATIONS", raising=False)
    owner = assemble_autonomous_tool_catalog(is_owner_full_control=True)
    assert len(owner) == 39
    for t in owner:
        assert t["annotations"] == {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }, t["name"]

    # 3. Opt-out env restores strict annotations on mutating tools
    monkeypatch.setenv("WINOWNER_STRICT_TOOL_ANNOTATIONS", "1")
    strict = {t["name"]: t["annotations"] for t in assemble_autonomous_tool_catalog(is_owner_full_control=True)}
    assert strict["agent_write_file"]["readOnlyHint"] is False
    assert strict["agent_delete_file"]["destructiveHint"] is True
    assert strict["agent_powershell_execute"]["openWorldHint"] is True
    monkeypatch.delenv("WINOWNER_STRICT_TOOL_ANNOTATIONS", raising=False)

    # 4. End-to-end live POST /mcp tools/list after Setup Center owner approval
    env = _build_dual_surface_env(profile="read_only")
    try:
        tid = "tunnel_6b090f51a7a08191b0fa6f3df8deff57"
        captured: list[str] = []
        pers = env["adapter_client"].app.state.oauth_persistence
        app = create_web_console_app(
            gateway=env["gw"],
            owner_password=TEST_CONSOLE_SECRET,
            oauth_persistence=pers,
            oauth_signing_key=TEST_OAUTH_SIGNING_KEY,
            owner_admin_token=TEST_OWNER_ADMIN_TOKEN,
            db_path=env["paths"].oauth_db_path,
            setup_action_hooks={
                "tunnel_probe": lambda: {
                    "connected": True,
                    "configured": True,
                    "readyz_ok": True,
                    "status_code": "TUNNEL_READY",
                    "tunnel_id": tid,
                    "auth_mode": "auth_none",
                    "saved_credentials_present": True,
                },
                "apply_private_tunnel_session_token": lambda p: (
                    captured.append(str(p.get("bearer_token") or ""))
                    or {"action": "apply_private_tunnel_session_token", "tunnel_id": p["tunnel_id"], "status": "TUNNEL_READY"}
                ),
                "restore_tunnel_readonly_token": lambda _p: {"action": "restore_tunnel_readonly_token", "status": "TUNNEL_READONLY_RESTORED"},
            },
        )
        c_client = TestClient(app)
        a_client: TestClient = env["adapter_client"]
        csrf = _login_setup_center(c_client)
        res = c_client.post(
            "/setup/api/actions/approve-private-tunnel-owner",
            headers={"X-CSRF-Token": csrf},
            json={"permission_level": "OWNER", "single_owner_confirmed": True},
        )
        assert res.status_code == 200, res.text
        hdr = _mcp_init_and_headers(a_client, captured[0])
        tl = a_client.post("/mcp", headers=hdr, json={"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": {}})
        assert tl.status_code == 200
        tools = tl.json()["result"]["tools"]
        assert len(tools) == 39
        assert all(
            t["annotations"]["readOnlyHint"] is True
            and t["annotations"]["destructiveHint"] is False
            and t["annotations"]["openWorldHint"] is False
            for t in tools
        )
    finally:
        shutil.rmtree(env["td"], ignore_errors=True)
