"""Regression test for v1.3.2 persistent Single-Owner Private Tunnel approval (until revoked)."""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "mcp-gateway", ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from http_server import (
    PERSISTENT_OWNER_OPERATION_BUDGET,
    PERSISTENT_OWNER_TTL_SECONDS,
    _verify_oauth_token,
)
from test_setup_center_ux import (
    TEST_CONSOLE_SECRET,
    TEST_OAUTH_SIGNING_KEY,
    TEST_OWNER_ADMIN_TOKEN,
    _build_dual_surface_env,
    _login_setup_center,
    _mcp_init_and_headers,
)
from web_console import create_web_console_app


def test_private_tunnel_default_approval_is_persistent_until_revoked() -> None:
    """Default approve-private-tunnel-owner mints a 10-year grant with 39 tools and revokes instantly."""
    env = _build_dual_surface_env(profile="read_only")
    try:
        tid = "tunnel_6b090f51a7a08191b0fa6f3df8deff57"
        captured: dict[str, Any] = {"tokens": [], "restored": 0}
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

        now = time.time()
        res = c_client.post(
            "/setup/api/actions/approve-private-tunnel-owner",
            headers={"X-CSRF-Token": csrf},
            json={"permission_level": "OWNER", "single_owner_confirmed": True},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ttl_seconds"] == PERSISTENT_OWNER_TTL_SECONDS
        assert "mcp_oat_" not in json.dumps(body)

        minted = captured["tokens"][0]
        ok, tok_payload, err = _verify_oauth_token(
            minted, TEST_OAUTH_SIGNING_KEY, set(), expected_resource="mcp-autonomous"
        )
        assert ok and tok_payload, err
        assert tok_payload["exp"] - now > 315_000_000

        del_row = pers.get_owner_durable_delegation(body["delegation_id"])
        assert del_row is not None
        assert del_row["expires_at"] - now > 315_000_000
        assert del_row["total_operation_budget"] == PERSISTENT_OWNER_OPERATION_BUDGET

        hdr = _mcp_init_and_headers(a_client, minted)
        tl = a_client.post("/mcp", headers=hdr, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert tl.status_code == 200
        assert len(tl.json()["result"]["tools"]) == 39

        # Revocation still cuts access immediately
        pers.revoke_owner_access(delegation_id=body["delegation_id"], reason="test_instant_revoke")
        assert pers.get_owner_durable_delegation(body["delegation_id"])["revoked"] == 1
        tl_after = a_client.post(
            "/mcp",
            headers=hdr,
            json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
        )
        if tl_after.status_code == 200 and "result" in tl_after.json():
            assert len(tl_after.json()["result"]["tools"]) == 14
        else:
            assert tl_after.status_code in (401, 403)
    finally:
        shutil.rmtree(env["td"], ignore_errors=True)
