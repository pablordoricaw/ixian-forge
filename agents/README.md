# Agents

Agent-facing configuration: what the [Coding Agent Configuration](../GLOSSARY.md) tells `ug` to set up on every Local Host, the few laptop files `ug` doesn't manage, and the Sandbox Host for Cloud Agents.

| Path | What it is |
| --- | --- |
| [coding-agent-config.json](coding-agent-config.json) | The Coding Agent Configuration published to `adb-ixian-forge` |
| [publish_coding_agent_config.py](publish_coding_agent_config.py) | `mise run agents:publish`: creates the configuration once, then updates it |
| [laptop/](laptop/) | Laptop files `ug` doesn't manage: `common/` for both Local Hosts, `linux/` and `macos/` per OS |
| [link_laptop_config.py](link_laptop_config.py) | `mise run laptop:link`: symlinks `laptop/` into the home directory |
| [write_pi_models.py](write_pi_models.py) | `mise run laptop:pi`: gives `pi` the Gemini and Foundry models and a default among them |
| [write_omnigent_config.py](write_omnigent_config.py) | `mise run laptop:omni`: points Omnigent at the workspace, with sessions going through the Unity Gateway |
| [modal-sandbox-host/](modal-sandbox-host/) | `mise run agents:sandbox:*`: the [Sandbox Host](#the-sandbox-host) on Modal |

## The Coding Agent Configuration

Two agents are enabled, each with the models whose API it speaks (ADR-0007). Claude Code is the default.

Both have:

- **Smart Routing**, over exact three-part model service names, so a new model only joins after review. Smart Routing routes subagent tasks only, never the first prompt. It is off for both agents for now: Databricks blocks `system.ai.openjev-qwen35-4b`, the model that makes its routing decisions (#16).
- **Unified Tracing** on. Traces land in `adb_ixian_forge.observability.unity_gateway_otel_spans` once tracing is set up ([infra/README.md](../infra/README.md#unified-tracing)).
- **MCP servers** from `system.ai.*`. That picks up every MCP service Databricks adds to `system.ai` later. `adb_ixian_forge.mcps.*` joins once it holds a service, because publishing refuses a schema with none.
- **No skills** yet. The Databricks agent skills come from the `databricks` plugin until #13 publishes them to `adb_ixian_forge.skills`.

**Claude Code** speaks the Anthropic Messages API, so its models are `adb_ixian_forge.models.claude-opus-5-6`, `claude-sonnet-5-6` (the default) and `claude-haiku-5-5`. They relay your own Claude subscription ([infra/README.md](../infra/README.md#the-workspace-root)), so sign in with `claude auth login` first. Databricks blocks the `system.ai` Claude models for this account (#16). Unity Gateway won't translate Messages requests to the OpenAI models in Foundry (#16). Its settings, shared by both Local Hosts, are in `agent_native_config.claude_code.managed_settings`: the plugins, their marketplace and the status line. `ug` writes them into Claude Code's managed settings. Keys `ug` controls (`apiKeyHelper`, `ANTHROPIC_*` and others, listed in the [Claude Code settings guide](https://docs.databricks.com/aws/en/ai-gateway/coding-agent-claude-code-settings)) must stay out: `ug` would skip them without an error, and `tests/test_coding_agent_config.py` checks for them.

**Codex** speaks the OpenAI Responses API, so its models are the OpenAI models in Microsoft Foundry ([infra/README.md](../infra/README.md#microsoft-foundry)): `adb_ixian_forge.models.gpt-6-1-sol` (the default), `gpt-6-astra` and `gpt-6-luna`. Its settings are in `agent_native_config.codex`: `requirements` (locked computer use and browser history access off) and `config` (fast mode on). Keep numbers out of both: they reach the laptop as floats (`4` becomes `4.0`), Codex rejects a float where it wants an integer, and `ug codex` then fails with "Could not build the Codex model catalog locally". That rules out `agents.max_concurrent_threads_per_session` for now. Keys `ug` owns in either section (`model`, `model_provider`, `model_providers`, `features.hooks` and others, in `ucode/ownership/codex.toml` in unity-gateway) must stay out, and the tests check for them.

The Operator has `EXECUTE` on every `system.ai` model: `account users` holds it on the `system.ai` schema. The workspace root grants it on the Foundry and Anthropic model services, with `USE CATALOG` and `USE SCHEMA` on their parents. Smart Routing fails at launch without it, so `agents:publish` checks each candidate before publishing. Publish only after the workspace root has created the model services.

### Publishing

Neither Terraform nor the Databricks SDK covers the coding-agent-configs API, so the configuration is published through `databricks api`, as the Operator (workspace admin). It needs the Unity Gateway Managed Configuration preview, which the workspace root turns on.

```sh
mise run agents:publish
```

The workspace holds one configuration. The first run creates it (`POST /api/ai-gateway/v2/coding-agent-configs`). Later runs update it in place (`PATCH` with an `update_mask` naming every top-level field, so a field removed from the file is cleared). A change reaches a Local Host only when `ug configure` runs there again: `ug` launches agents from the copy it saved in `/etc/unitygateway/managed-settings.json`, not from the workspace. Check what the workspace holds with:

```sh
databricks api get /api/ai-gateway/v2/coding-agent-configs -p adb-ixian-forge
```

Edit the file, not the configuration in the Unity Gateway UI: the next publish overwrites UI changes.

## A Local Host

On each laptop, once the configuration is published:

```sh
uv tool install git+https://github.com/databricks/unity-gateway   # Python 3.12+, which mise pins
ug configure --workspace "$(terraform -chdir=infra/platform output -raw workspace_url)"
mise run laptop:link
ug claude      # or: ug codex
```

`ug configure` signs in with OAuth through the browser and sets Claude Code and Codex up from the published configuration. Per user, it writes `~/.claude/ucode-settings.json`, the MCP servers in `~/.claude.json` and its own state in `~/.ucode`. It also tries to update Claude Code's machine-wide managed settings (`/etc/claude-code/managed-settings.json` on Linux, `/Library/Application Support/ClaudeCode/managed-settings.json` on macOS), which needs an administrator password. Don't put any of these files in the repo. `ug upgrade` updates `ug`. `ug status` and `ug doctor` show and check the setup.

Smart Routing is off for now. When it is back on, it needs Claude Code 2.1.290 or later, and Codex CLI 0.171.0 or later.

### Pi

Pi uses the four Gemini 4 models ([infra/README.md](../infra/README.md#gemini-enterprise)) and the three OpenAI models in Microsoft Foundry ([infra/README.md](../infra/README.md#microsoft-foundry)), and it isn't in the Coding Agent Configuration. `ug` 0.2.2 reads the models a configuration names for Pi in `sources` but never passes them on, so `ug pi` would offer `system.ai` models instead (#17; the latest `ug` on 2026-12-26 does the same). Until that is fixed, set up plain `pi`:

```sh
mise run laptop:pi
pi
```

The task adds the `databricks-gemini` and `databricks-openai` providers to `~/.pi/agent/models.json` and keeps the rest of the file. It takes the workspace URL from the `adb-ixian-forge` CLI profile, and Pi gets its tokens from `ug auth-token`, so the file holds no secret. It also makes `gemini-4-argon` Pi's default in `~/.pi/agent/settings.json`; pick another with `--model` or `/model`. Then run `/logout` in Pi and remove the Anthropic login, if there is one: a model picked from a provider you are logged in to directly skips the gateway. Run the task again after the Gemini or Foundry models change. Unity Gateway traces each of Pi's model requests, but Pi sends no spans of its own, and `ug configure` doesn't manage this setup.

The Claude models are left out. Their provider service relays the caller's Claude login, and Pi sends only a Databricks token, so the gateway refuses it: "This Anthropic Model Provider Service uses relayed authentication and can only be invoked by a relayed (credential-swapped) request" (checked 2026-12-26). Anthropic also [limits subscription logins](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use) to Claude Code and its other native apps. Claude in Pi through the gateway would need a provider service with its own credential, such as an Anthropic API key (ADR-0007 holds that in reserve).

### Omnigent

Each laptop is also an Omnigent Local Host: a session started from the web UI or the mobile app runs here. It needs tmux, Node, Python and, on Linux, bubblewrap. [Install the Omnigent CLI](https://docs.databricks.com/aws/en/omnigent/), and do the steps above first, Pi included. Then:

```sh
omnigent login "$(terraform -chdir=infra/platform output -raw workspace_url)/omnigent"
mise run laptop:omni
omnigent host enable   # a per-user service, so the host is there after a reboot
```

Run `omnigent host enable` from a plain terminal, not from inside a Coding Agent session: the service keeps some of that shell's environment variables, such as `PATH` and `CLAUDE_CODE_*`.

`omnigent host status` shows the connection, and `omnigent host disable` removes the service. After changing the config, or after `mise run laptop:omni` changes it, restart the host.

The task sets `server`, starts Claude Code and Codex through `ug`, and adds a provider entry each for Codex and Pi in `~/.omnigent/config.yaml`, and keeps the rest of the file. Without those entries the web UI shows the two as not configured. Don't add providers of your own for Codex or Pi. The file isn't linked from the repo, because Omnigent writes the laptop's host id and the workspace URL into it.

| Agent | How its model calls reach the Unity Gateway |
| --- | --- |
| Claude Code | `ug claude`, which runs the proxy that relays the Claude subscription |
| Codex | `ug codex`; `ug configure` also sets the gateway machine-wide in `/etc/codex` |
| Pi | Its own `~/.pi/agent`, set up by `mise run laptop:pi` |

Two things skip the gateway and use the Claude subscription directly:

- **Automatic session titles** for Claude Code sessions. Omnigent 0.27.0 generates them with plain `claude`. Turn them off in the Omnigent settings, in each browser and app.
- **Agents on the Claude SDK harness**, such as the bundled `polly` and `debby`. The settings here cover only the native Claude Code, Codex and Pi sessions.

### Laptop files

`mise run laptop:link` links `laptop/common` and the part for this OS into the home directory, adding a dot to the first path segment: `laptop/linux/claude/settings.json` becomes `~/.claude/settings.json`. A file already at a target is renamed to `<name>.pre-ixian-forge` first (`.pre-ixian-forge.1` and so on if that is taken), so nothing is overwritten. That includes a file a tool saved in place of an earlier link: rerunning the task puts the link back. Running it again otherwise changes nothing.

Run it from the checkout that stays put (not a worktree you will delete), because the links point into it.

| File | Why it isn't in the Coding Agent Configuration |
| --- | --- |
| `common/claude/statusline.sh` | A script. The configuration's `statusLine` runs `~/.claude/statusline.sh` when it exists, so a host without `laptop:link` just has no status line. It needs `jq` |
| `linux/claude/settings.json` | The herdr `SessionStart` hook (Omarchy only; it runs only if herdr installed its script) and the theme |
| `macos/claude/settings.json` | The theme |

Claude Code and `ug` write to `~/.claude/settings.json` too: `/theme`, `/model`, and Smart Routing, which sets `model` for a session and restores it afterwards. Through the link those writes land in the repo, so check `git status` after changing a setting, and commit or revert it.

## The Sandbox Host

Cloud Agents run on a Modal sandbox that is an Omnigent Host, owned by `sp-cloud-agents` (ADR-0008). The Operator starts it from a laptop, then works with Codex on it from the Omnigent mobile app, through one session that `sp-cloud-agents` shares. It costs money while it runs, and stops after 24 hours at most.

[modal-sandbox-host/README.md](modal-sandbox-host/README.md) is the runbook: setting it up, daily use, what the agent can reach, and removing it.
