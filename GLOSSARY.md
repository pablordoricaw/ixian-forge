# ixian-forge

The infrastructure and configuration for a personal AI coding setup: where coding agents run, which models they call, and how they are coordinated.

## Language

### Agents and where they run

**Operator**:
The owner, acting as the human who provisions the setup and launches Hosts, as opposed to a Coding Agent.
_Avoid_: Admin, user

**Coding Agent**:
An AI agent (e.g. Claude Code, Codex) that reads and writes code on the owner's behalf.
_Avoid_: Bot, assistant

**Omnigent**:
The meta-harness that launches, coordinates and governs Coding Agent sessions across Hosts.
_Avoid_: Orchestrator, harness (unqualified)

**Host**:
A machine registered with Omnigent that runs Coding Agent sessions.
_Avoid_: Runner, worker, node

**Local Host**:
A Host that is one of the owner's laptops (the Omarchy laptop or the MacBook Pro).
_Avoid_: Local machine, dev box

**Sandbox**:
An isolated cloud environment for running untrusted or agent-written code, regardless of which provider runs it.
_Avoid_: Container, VM, cloud sandbox

**Databricks Sandbox**:
A Sandbox provided by Databricks' serverless compute. It isn't available to this setup's workspace yet.

**Modal**:
The Sandbox provider in use now. The Operator starts its Sandboxes from this repo, not through Omnigent.

**Sandbox Host**:
A Host that is a Sandbox.
_Avoid_: Cloud Host, remote host

**Standing Session**:
The one Coding Agent session on the Sandbox Host that `sp-cloud-agents` owns and shares with the Operator. It continues when the Sandbox is replaced.
_Avoid_: Shared session, main session

**Cloud Agent**:
A Coding Agent session running on a Sandbox Host.
_Avoid_: Remote agent, background agent

**Local Agent**:
A Coding Agent session running on a Local Host.

### Models

**Unity Gateway**:
The single governed entry point through which every Coding Agent's model traffic flows.
_Avoid_: AI Gateway, Unity AI Gateway, model proxy

**Coding Agent Configuration**:
The workspace's one published description of which Coding Agents run, which models and MCP servers they use, and their Smart Routing and tracing settings. `ug` applies it on each Local Host.
_Avoid_: Agent config, managed config, ug config

**Smart Routing**:
Unity Gateway choosing, per subagent task, which of a Coding Agent's candidate models answers.
_Avoid_: Smart Router (the docs use both), model routing

**Unified Tracing**:
Unity Gateway writing every Coding Agent's traces to one Unity Catalog table, `unity_gateway_otel_spans`.
_Avoid_: Telemetry, trace table (unqualified)
