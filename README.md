# ixian-forge

The infrastructure and agent-facing configuration for a personal AI coding setup: where Coding Agents run, which models they call through the Unity Gateway, and how Omnigent coordinates them. See [GLOSSARY.md](GLOSSARY.md) for the vocabulary and [docs/adr/](docs/adr/) for the decisions behind the design.

## Toolchain

Terraform, Python and uv are pinned in [mise.toml](mise.toml), so every Local Host gets the same versions:

```sh
mise trust
mise install
```

## Databricks Terraform SRA

This repo started from the [Databricks Terraform Security Reference Architecture](https://github.com/databricks/terraform-databricks-sra). The SRA is no longer in the working tree. The `sra-reference` tag keeps it available as a reference:

```sh
git show sra-reference:azure/README.md
git worktree add ../sra-reference sra-reference
```
