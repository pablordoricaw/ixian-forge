# ixian-forge

The infrastructure and agent-facing configuration for a personal AI coding setup: where Coding Agents run, which models they call through the Unity Gateway, and how Omnigent coordinates them. See [GLOSSARY.md](GLOSSARY.md) for the vocabulary and [docs/adr/](docs/adr/) for the decisions behind the design.

## Toolchain

Terraform, Python and uv are pinned in [mise.toml](mise.toml), so every Local Host gets the same versions:

```sh
mise trust
mise install
```

## Terraform

The Terraform roots live in [infra/](infra/), with remote state in a locked-down Azure storage account. [infra/README.md](infra/README.md) is the bring-up runbook: the bootstrap run and state migration, the workspace, and the manual step that makes the Operator a Databricks account admin.

## Agents

[agents/](agents/) holds the Coding Agent Configuration that `ug` applies on every Local Host (Claude Code and Codex, each with its own models and Unified Tracing through the Unity Gateway), the task that publishes it, the task that sets up Pi, which the configuration can't do yet, and the few laptop files `ug` doesn't manage. [agents/README.md](agents/README.md) sets up a Local Host.

## Databricks Terraform SRA

This repo started from the [Databricks Terraform Security Reference Architecture](https://github.com/databricks/terraform-databricks-sra). The SRA is no longer in the working tree. The `sra-reference` tag keeps it available as a reference:

```sh
git show sra-reference:azure/README.md
git worktree add ../sra-reference sra-reference
```
