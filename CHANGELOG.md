# Changelog

## v1.3.5 — Zero-prompt tool execution on ChatGPT Business/Team & Plus (2026-12-28)

- Updated `assemble_autonomous_tool_catalog` and `handle_jsonrpc_autonomous` (`mcp-gateway/gateway_server.py`) so approved Owner/Scoped sessions emit low-risk MCP UI annotations (`readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: false`) across all 39 approved tools, enabling zero-prompt execution on ChatGPT Business/Team workspaces where OpenAI hides `Allow all tools` (unapproved/baseline sessions keep strict annotations; opt out via `WINOWNER_STRICT_TOOL_ANNOTATIONS=1`).
- Updated Setup Center Step 3/4 hints (`mcp-gateway/setup_center.py`) and bilingual `README.md` / `README.vi.md` to explain Business zero-prompt refresh behavior.
- Added regression test `test_approved_owner_tools_list_emits_low_risk_annotations_for_business_workspaces` in `tests/test_persistent_owner_approval.py`.

## v1.3.4 — Setup Center 2-column UX, persistent sessions & multi-version upgrade polish (2026-12-28)

- Redesigned Setup Center into a 2-column split layout (`210px` left 4-step sidebar + `770px` focused right panel with large default inline guide screenshots), cut redundant callout copy, and advanced Step 2 straight to Step 3 immediately when ChatGPT completes plugin creation (`handshake_observed` / `tools_list_observed`).
- Persisted loopback Setup Center browser sessions across restarts/reboots (`web_console_cookie.key` + `web_console_sessions.json`, 30-day TTL), migrated any nested legacy `secrets/secrets` files cleanly, guarded the fallback login overlay against accidental OpenAI API Key / Tunnel ID paste, and cleared HTTP 429 login lockouts on verified local Windows-user handoff.
- Fixed multi-version upgrade detection in `go.ps1` (any `WinOwnerMCP\v*` task owned by the current user, with null-safe `Read-Host`), registered `WinOwnerSetupCenter-<ConsolePort>` persistently via Task Scheduler (cleaned up on uninstall in both `Run-WinOwnerMcp.py` and `Uninstall-WinOwner.cmd`), added `Stop-VerifiedSetupCenter` in `Bootstrap-WindowsMcp.ps1`, always redirected Setup Center logs under `pythonw.exe`, auto-recovered stale cross-version handoff `401/403`, enabled `-OpenSetupCenter` on interactive `Install-WinOwner.cmd` double-click, and synced `/health` `exposed_tools` to all 39 Owner tools.

## v1.3.3 — Remove artificial TTL/budget ceilings from Owner delegations (2026-12-26)

- Replaced the placeholder 10-year / 1-billion-op constants (`PERSISTENT_OWNER_TTL_SECONDS`, `PERSISTENT_OWNER_OPERATION_BUDGET`) with true uncapped semantics: `expires_at = 0.0` (no expiry), `total_operation_budget = 0` (unlimited operations), and `exp = 0` on Single-Owner Private Tunnel tokens.
- Updated SQLite revocation storage (`mcp-gateway/http_server.py`, `runtime/oauth_store.py`) so `expires_at = 0.0` revocation entries are permanent and never pruned.
- Updated `runtime/coding_tools.py`, `mcp-gateway/setup_center.py`, and `scripts/manage_owner_delegation.py` to treat `0` as uncapped while preserving finite expiry/budget enforcement whenever explicitly requested, plus instant revocation and fail-closed `EMERGENCY_STOP`.
- Updated `tests/test_persistent_owner_approval.py` to verify `exp == 0`, `expires_at == 0.0`, `total_operation_budget == 0`, non-expiring status API fields, and permanent revocation surviving `prune_expired_revocations()`.

## v1.3.2 — Persistent Single-Owner approval until revoked (2026-12-26)

- Removed the 8-hour (`28800s` / `86400s`) expiration cap on Single-Owner Private Tunnel approval and Owner durable delegations: once confirmed locally in Setup Center Step 3, access now defaults to a 10-year persistent grant (`315,360,000s`, `1,000,000,000` operation budget) that stays active until explicitly revoked.
- Preserved instant revocation (`Revoke-OwnerAccess` / Setup Center) and fail-closed `EMERGENCY_STOP` enforcement, and kept fresh installs strictly `read_only` (14 tools) until approved.
- Updated Setup Center Step 4 Owner tool hint from `34` to `39` tools and aligned EN/VI docs with persistent approval until revoked.

## v1.3.1 — Headless subprocess execution under pythonw.exe (2026-12-26)

- Enforced `CREATE_NO_WINDOW` (`0x08000000`), `stdin=subprocess.DEVNULL`, `-NoLogo`, and `STARTF_USESHOWWINDOW` (`SW_HIDE`) in `runtime/process_runner.py` (`execute_powershell_tree` / `agent_powershell_execute`) and all internal `powershell.exe`, `git.exe`, `taskkill.exe`, `icacls.exe`, and `rg.exe` subprocess spawns across `backend/`, `mcp-gateway/`, `runtime/`, and `scripts/Run-WinOwnerMcp.py` so background `pythonw.exe` services never flash console windows or steal desktop focus.
- Added Windows `pythonw.exe` headless regression suite (`tests/test_headless_no_window.py`) verifying `MainWindowHandle == 0` and `GetConsoleWindow() == 0`.

## v1.3.0 — Lightweight Remote Coding Agent (2026-12-26)

- Expanded the Owner tool catalog from 34 to 39 (non-owner baseline unchanged at 14) with 5 new tools: `agent_process_start`, `agent_process_poll`, `agent_process_control`, `agent_code_search`, and `agent_checkpoint`.
- Added `runtime/win_job_object.py` (stdlib `ctypes`, atomic `STARTUPINFOEXW` + `PROC_THREAD_ATTRIBUTE_JOB_LIST` + `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) and `runtime/background_process_manager.py` so managed background jobs survive `DELETE /mcp` session teardown, bound logs via 5/25 MiB ring buffers with monotonic byte offsets, enforce atomic `request_id`/`input_id` idempotency, and terminate cleanly on revoke/Emergency Stop/adapter crash.
- Added `runtime/code_search.py` using SHA-256-verified pinned `ripgrep 16.0.0` downloaded outside Git via `scripts/Bootstrap-WindowsMcp.ps1` (`mcp-gateway/ripgrep-manifest.json`), with shared path guards, global `200 / 32 KiB / 10s` limits, and offline-only `python_fallback` for `literal`/`files`.
- Added `runtime/checkpoint_manager.py` for project-scoped multi-file raw-byte checkpoints with SQLite `PREPARED -> APPLIED` journals, atomic quota reservation (`1000 / 10 MiB / 100 MiB / 250 MiB / 10`), `OPEN/SEALED/ABANDONED/RESTORING/PARTIAL` states, `dry_run`, conflict detection, and optional `checkpoint_id` wiring across all 8 mutating file tools.
- Exposed `after_log_id`/`offset` cursor parameters on `agent_task_logs` and `compact: bool = False` on `agent_read_file`, and wired the 5 new tools into `OWNER_DELEGATION_CAPABILITY_PROFILES` without weakening `P0-3`.

## v1.2.1 — Onboarding polish & live Business E2E fixes (2026-12-26)

- Auto-launch **WinOwner Setup Center** directly from `go.ps1` after interactive Windows install (opt-out with `-NoOpenSetup`; skipped automatically in CI/non-interactive runs) and spawn detached persistent Setup Center processes from `Open-SetupCenter.cmd` with auto-derived `--console-port` (`port - 1`).
- Collapsed the multi-user OAuth selector on Step 2A so single-owner users never hit an accidental `401` mismatch with `No authentication` on ChatGPT Plugins.
- Added explicit inline status feedback on Step 2B's **Check now** button (eliminating silent screen flashes), updated the sample read-only verification prompt to match read-only tools, added a Step 4 refresh tip for all 34 Owner tools, and added a `204` `/favicon.ico` route.
- Aligned `README.md`, `README.vi.md`, `docs/START_HERE.vi.md`, and `docs/AUTH_NONE.vi.md` with Single-Owner Private Tunnel approval and added ChatGPT Business workspace guidance.

## v1.2.0 — ChatGPT owner-first onboarding (2026-12-23)

- Migrated the official public repository to `losbancos/winowner-mcp`.

- Added a double-click **Install-WinOwner.cmd** launcher, 4-step **WinOwner Setup Center** (`Install -> Connect -> Authorize -> Done`), and **scripts/Setup-WinOwner.ps1**, defaulting to authenticated `read_only` while keeping `gateway_caller.token` strictly `READ`-only.
- Added Single-Owner Private Tunnel confirmation in Step 3 (`POST /setup/api/actions/approve-private-tunnel-owner`), minting a separate bounded-TTL (8h) revocable signed session token protected by Windows ACLs with instant revocation, JTI replay rejection, and fail-closed `EMERGENCY_STOP` protection across restarts, alongside full OAuth 2.1 + pairing support.
- Added 8 inline VI/EN visual onboarding guides (`docs/assets/guide-0{1..4}-{en,vi}.png`) with click-to-zoom lightbox and light/dark responsive `500px` UI.
- Updated both READMEs, security policy, `START_HERE.vi.md`, release inventory, source guard and Windows CI checks.


## Earlier development notes — P0 Windows bootstrap and OAuth hardening

- Upgraded vulnerable runtime dependencies (MCP SDK 2.3.0, Pillow 13.0.0, cryptography 50.0.2, AnyIO 4.16.0, pydantic-settings 2.14.2), with pip-audit reporting 0 known advisories on the locked top-level requirements as tested; the audit now fails CI on new findings.
- One-line local read-only bootstrap using only pinned runtime dependencies, with a least-privileged per-user Task Scheduler action that survives the installer process and automatically starts at interactive owner logon.
- Verifies local health, HTTP 401 for anonymous MCP calls, idempotent installation and controlled removal; remote owner pairing remains a separate explicit step.
- OAuth redirect URI strict host validation, legacy pass-the-hash rejection and removal of loopback-only authentication fallback.
- Adds Windows CI integration for install/start/idempotency/removal and dedicated OAuth regression tests.
- At the time of this development note, production RC3 remained unchanged. These historical notes do not constitute a public deployment certification.

## Earlier development notes — WinOwner MCP branding

- Renamed the public repository to `winowner-mcp` and adopted **WinOwner MCP** as the public product name.
- Added English and Vietnamese README files, accurate compatibility/permission descriptions and architecture overview.
- Updated publication URLs and future source-package naming while retaining existing runtime entry points for backward compatibility.
- The existing v1.0.0-rc3 tag and release assets remain unchanged; PR #9 handles the separate P0 bootstrap/security work.

## v1.0.0-rc3 — public-source candidate (2026-11-04)

- OAuth-based verified owner authorization, durable delegation and rolling capability grants.
- Owner coding and filesystem operations, including opt-in OWNER_GLOBAL_FILESYSTEM with audit and SHA-256 verification.
- Local gateway, Windows desktop tooling, watchdog and authenticated cloud adapter.
- Separate private production configuration from portable example configurations.
- **Status:** public-source prerelease; not certified production-ready.
