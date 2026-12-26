<div align="center">

# WinOwner MCP v1.3.1

**Your Windows PC. Your AI agent. Your control.**

Connect ChatGPT to your own Windows workstation for remote coding, file and Git workflows, and desktop automation — through an authorized MCP tunnel.

[![Release](https://img.shields.io/github/v/release/losbancos/winowner-mcp?label=release)](https://github.com/losbancos/winowner-mcp/releases/latest)
[![CI](https://github.com/losbancos/winowner-mcp/actions/workflows/ci-security.yml/badge.svg?branch=main)](https://github.com/losbancos/winowner-mcp/actions/workflows/ci-security.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4)](#system-requirements)
[![39 tools](https://img.shields.io/badge/owner%20catalog-39%20tools-2563eb)](docs/CAPABILITIES.md)

**English** | [Tiếng Việt](README.vi.md)

[Quick Start](#quick-start) · [Features](#key-features) · [39 Tools](docs/CAPABILITIES.md) · [Security](#security--permissions) · [Troubleshooting](#troubleshooting)

</div>

## Quick Start

**1. Install → 2. Connect → 3. Authorize → 4. Ready**

On Windows 10/11 x64, open **Command Prompt (CMD)** and run the version-pinned installer:

```cmd
powershell -NoP -C "irm https://github.com/losbancos/winowner-mcp/raw/v1.3.1/go.ps1|iex"
```

This command downloads and executes the project's installer. Prefer reviewing `go.ps1` first, or use the [release ZIP and SHA-256 checksum](https://github.com/losbancos/winowner-mcp/releases/tag/v1.3.1), extract it, and double-click `Install-WinOwner.cmd`.

You need an eligible ChatGPT workspace with permission to add custom MCP servers, an authorized OpenAI Platform organization, and an outbound Internet connection. See [requirements](#system-requirements).

| Step | What to do |
|---|---|
| **1 · Install** | Setup Center opens automatically after installation. Confirm local checks pass (`LOCAL_READY`). |
| **2 · Connect** | Create a Runtime API key and private Tunnel ID, enter them in Setup Center, then add the tunnel as a custom MCP server in ChatGPT. Verify a real read-only call (`CHATGPT_CONNECTED`). |
| **3 · Authorize** | Keep Read-Only, choose Scoped folders, or confirm Owner access locally. Review the scope and time limit. |
| **4 · Ready** | Click Refresh in ChatGPT plugin settings, then verify the available tools and permissions. Use Setup Center to manage or revoke access. |

Installed by default in `%LOCALAPPDATA%\WinOwnerMCP\v1.3.1`. Reopen the bilingual wizard with `Open-SetupCenter.cmd` or `Check-WinOwner.cmd -OpenSetupCenter`.

### Connect to ChatGPT

<details>
<summary><b>Open the illustrated connection guide (4 steps)</b></summary>

Use an approved OpenAI organization and ChatGPT workspace. The four illustrated UI guides below use example identifiers (`tunnel_1234...`), not real account credentials.

#### Step 1 · Create a Runtime API key

[OpenAI API keys](https://platform.openai.com/settings/organization/api-keys) · [Official Secure MCP Tunnels guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

![Step 1 — Create runtime API key: name it, review permissions carefully, and use it only for the local tunnel client](docs/assets/guide-01-en.png)

1. **Name the key:** enter a recognizable name such as `WinOwner MCP Runtime`.
2. **API permissions:** the screenshot shows `All` as a **demo selection, not a requirement**. For an actual runtime key, choose `Restricted` with **Tunnels Read + Use** when available; creating or editing the tunnel is a separate permission (**Tunnels Read + Manage**) for the authorized administrator. `All` grants broader API access than this tunnel client needs. See the [OpenAI permission requirements](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
3. **Create the key:** click **Create secret key** and keep it private (use it for the local `tunnel-client` only; never paste the key in chat messages, Git commits, or screenshots).
   - *Using ChatGPT Business?* Select an authorized Platform organization and the intended ChatGPT workspace; verify their permissions.

#### Step 2 · Create a Private Tunnel

[OpenAI Tunnels](https://platform.openai.com/settings/organization/tunnels) · [Official tunnel-client end-user guide](https://github.com/openai/tunnel-client/blob/master/docs/end-user-guide.md)

![Step 2 — Create tunnel: name it winowner-mcp, select your authorized org and workspace, and copy the Tunnel ID](docs/assets/guide-02-en.png)

1. **Name the tunnel:** enter a name such as `winowner-mcp` and a short description such as `WinOwner MCP`.
2. **Select organization and workspace:** choose the authorized OpenAI organization and target **ChatGPT workspace** (including your **ChatGPT Business workspace** if using Business; for personal/single-org setups, keep your default organization and workspace).
3. **Create the tunnel:** click **Create**, then copy the generated `Tunnel ID` (`tunnel_...`).

Next, paste your `Tunnel ID` and Runtime API key into **WinOwner Setup Center** (`Open-SetupCenter.cmd`, opened automatically after install) and click **Connect and continue** (optional CLI fallback: `Connect-ChatGPT.cmd` in `%LOCALAPPDATA%\WinOwnerMCP\v1.3.1`).

#### Step 3 · Create the ChatGPT Plugin

[ChatGPT plugins](https://chatgpt.com/plugins) · [Official Secure MCP Tunnels guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [About Authentication None (Vietnamese)](docs/AUTH_NONE.vi.md)

![Step 3 — Add custom MCP server: choose Tunnel, paste the Step 2 Tunnel ID, set Authentication, and review risks](docs/assets/guide-03-en.png)

1. **Open the custom connector dialog:** click **Add > Add custom MCP server** on the ChatGPT Plugins page.
2. **Enter plugin details:** enter `winowner-mcp` and an optional short description (e.g., `remote desktop`).
3. **Select Tunnel & paste the ID:** switch **Connection** to **Tunnel** and paste your `Tunnel ID` from Step 2.
4. **Authentication & confirmation:** keep **Authentication** on **No authentication** for your **personal single-owner private tunnel**. Connections start in safe **`read_only` (`Read`)** mode (`gateway_caller.token` stays read-only). To unlock `Scoped` or `Owner` capabilities, confirm access once locally in **WinOwner Setup Center (Step 3)** — issuing a dedicated, revocable 8-hour signed session token separate from `gateway_caller.token` (OAuth 2.1 with host pairing remains supported for multi-client setups). Read the trust warning, check **I understand and want to continue**, and click **Create as a plugin**.
   - *Tip:* Custom plugins do not appear on the main Plugins store list — open a **New chat** and type `@<your-plugin-name>`, or click **Manage** (`chatgpt.com/settings/plugins-settings`). After approving Owner access in Step 3, click **Refresh** in Plugin settings (or open a new chat) so ChatGPT loads all 39 tools.

#### Step 4 · Plugin Permissions (optional)

[Managing app permissions in ChatGPT](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt)

![Step 4 — Plugin permissions (optional): configure ChatGPT confirmation prompts vs elevated risk of Allow all tools](docs/assets/guide-04-en.png)

This step is **optional and not required to connect**.

1. **Open the plugin settings:** go to `Plugin settings > winowner-mcp`.
2. **Open Permissions:** choose when ChatGPT prompts for confirmation (`Always ask`, `Allow read-only tools`, `Allow low-risk tools`, or `Allow all tools`).
3. **Prefer confirmations or keep them enabled for sensitive tools:** you may choose `Allow all tools` as shown to reduce repeated ChatGPT popups once WinOwner authorization is active, noting the **elevated risk** label.

**ChatGPT approval vs. backend permissions:** ChatGPT approval settings only control UI confirmation prompts. The WinOwner backend and Windows OS independently check your host-approved signed session token (or OAuth grant), TTL, revocation list, Emergency Stop, and workspace policy on every request. Selecting `Allow all tools` never bypasses backend checks.

</details>

### Verify the connection

| State | Evidence |
|---|---|
| `LOCAL_READY` | Local service and anonymous HTTP 401 checks |
| `TUNNEL_READY` | Tunnel task and ready probe; not proof of ChatGPT access |
| `CHATGPT_CONNECTED` | A real authenticated read-only tool call |
| `OWNER_VERIFIED` / `OWNER_CONTROL_READY` | Local owner approval or OAuth pairing; verify the active scope and grants |

If an upgrade still exposes the older 34-tool catalog, use **Refresh** in plugin settings or start a new chat. If the server itself still reports the old catalog, diagnose the runtime rather than assuming refresh fixes it. See [installation](docs/INSTALLATION.md) and [connection troubleshooting](docs/TROUBLESHOOTING.md).

## Overview

WinOwner is an independent open-source MCP gateway. Code, commands and desktop operations run on your Windows PC, not a replacement cloud VM. Tool inputs and selected outputs are transmitted to ChatGPT; avoid sharing sensitive content unnecessarily. Local services bind to loopback, and the private tunnel connects the authorized client.

## Key features

**New in v1.3.0 — lightweight remote coding**

| Capability | What it is for |
|---|---|
| Background processes | Start, list, poll logs and stop managed builds, tests or dev servers; bounded logs and execution deadlines. |
| Code search | Find symbols and text using pinned, verified ripgrep; explicit limited offline fallback. |
| Multi-file checkpoints | Track supported file changes and preview restore conflicts. Use Git/backups as well; do not rely on checkpoints as your only backup. |
| Compact reads & log cursors | Request line ranges, compact file results and paged task logs to reduce unnecessary output. |

Existing workflows include scoped file editing, Git inspection, command/test execution, owner-approved desktop observation and interaction, diagnostics, updates and uninstall. [Changelog](CHANGELOG.md) · [Release notes](https://github.com/losbancos/winowner-mcp/releases/tag/v1.3.1).

## Usage examples

Start with a disposable or explicitly approved project folder. These are example prompts, not claims that every action is already authorized:

- **Read-only:** "List my approved workspaces and summarize Git status without modifying files."
- **Search:** "Find occurrences of a function name in this project and show relevant lines."
- **Build/test:** "After approval, run the project's tests; report progress and the exit status."
- **Recovery:** "Create a checkpoint for these files, make the approved edits, and show a dry-run restore plan if needed."

For long jobs, use the managed process tools with explicit deadlines. Inspect the final status and stop/cleanup result. For changes, check Git diff and test results before accepting them.

## Capabilities — 39 tools

The full cloud owner catalog is **up to 39 tools**: 14 baseline + 25 additional entries. Discovery is not authorization; effective permissions depend on the active identity, workspace and grant. The local/legacy catalog differs.

| New tool | Purpose |
|---|---|
| `agent_process_start` | Start a managed process |
| `agent_process_poll` | List jobs or read logs by offset |
| `agent_process_control` | Send authorized input or stop a job |
| `agent_code_search` | Bounded search |
| `agent_checkpoint` | Create, list, seal or restore supported checkpoints |

[Complete 39-tool inventory and permission boundaries](docs/CAPABILITIES.md). Validate any sensitive operation in a disposable project before using it on production data.

## Architecture

```mermaid
flowchart LR
  C["ChatGPT"] --> T["Private MCP tunnel"]
  T --> G["Local Windows MCP gateway"]
  G --> P["Identity + policy + grants"]
  P --> F["Workspace / Git"]
  P --> J["Commands / managed jobs"]
  P --> D["Desktop"]
```

The gateway stays on loopback (`127.0.0.1:8768` by default); the official OpenAI `tunnel-client` provides outbound connectivity. No automatic Windows privilege elevation.

## System requirements

- Windows 10 or 11 x64; Windows PowerShell 5.1.
- Python 3.12 (the installer can use winget where available).
- An eligible ChatGPT account/workspace and OpenAI Platform permissions for the runtime key and tunnel.
- Active Windows user session; interactive desktop actions require an unlocked desktop. Keep the PC and its network connection available.

## Security & Permissions

WinOwner defaults to `read_only`. **Read-Only / Scoped / Owner** are distinct host authorization profiles, not ChatGPT confirmation preferences. ChatGPT approval settings cannot grant host permissions. Use the least privilege needed and prefer confirmations for sensitive actions.

- Private tunnel for a trusted single-owner setup; OAuth 2.1 with pairing for multi-client setups. Never put API keys, tokens or real tunnel identifiers in chat, screenshots or issues.
- Local approval, revocable grants, Windows ACLs and Emergency Stop are separate controls. Treat command execution as trusted execution, not an OS sandbox.
- Tool discovery, CI passing, and local health checks do not certify all security or live operations. Test revoke, process termination and recovery behavior in an isolated workspace before production use.

**Manage locally:** `Open-SetupCenter.cmd`, `Grant-OwnerAccess.cmd`, `Show-OwnerKey.cmd`, `Revoke-OwnerAccess.cmd`, `Disconnect-ChatGPT.cmd` and `Uninstall-WinOwner.cmd`. [Security policy](SECURITY.md) · [Advanced setup](docs/ADVANCED_CHATGPT.vi.md) · [Authentication None](docs/AUTH_NONE.vi.md).

## Troubleshooting

| Symptom | First check |
|---|---|
| Install or local health fails | `Check-WinOwner.cmd`, Python and ports; see `WinOwner-SETUP-RESULT.txt` |
| HTTP 401 / tool denied | Verify tunnel identity, workspace scope and active grant; never disable backend checks |
| Old tool count after upgrade | Check local release/health and Refresh plugin; then open a new chat if needed |
| Tunnel disconnected / 429 | Check tunnel task and network |
| Need to stop access | Use local Emergency Stop and revoke the grant; check that managed jobs have stopped |

[Full troubleshooting](docs/TROUBLESHOOTING.md) · [Installation and uninstall](docs/INSTALLATION.md) · [Report a bug](https://github.com/losbancos/winowner-mcp/issues/new/choose)

## License

[MIT](LICENSE) · [Contributing](CONTRIBUTING.md) · [Releases](https://github.com/losbancos/winowner-mcp/releases) · [CI](https://github.com/losbancos/winowner-mcp/actions).

Independent project; not affiliated with OpenAI or Microsoft.
