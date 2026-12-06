---
status: accepted
---

# Serverless workspace through azapi until azurerm supports compute mode

The serverless-only workspace (ADR-0001) is an `azapi_resource` of type `Microsoft.Databricks/workspaces@2026-01-01` with `properties.computeMode = "Serverless"`, not an `azurerm_databricks_workspace`. As of azurerm 4.81.0, `azurerm_databricks_workspace` has no compute-mode argument. Every workspace it creates is classic, and its options (`custom_parameters` for VNet injection, managed resource group, managed-disk keys, NSG rules) are ones a serverless workspace doesn't take.

## Considered Options

- **`azurerm_databricks_workspace`**: rejected, because it can't express compute mode.
- **A classic workspace in azurerm**: rejected by ADR-0001.

## Consequences

- `plan` shows the workspace as a JSON body, not typed arguments. azapi still checks the body against the ARM schema for the pinned API version at `validate`.
- The ARM API version is pinned in code (and in the platform tests) and is bumped by hand.
- Supersede this ADR when `azurerm_databricks_workspace` supports compute mode. Move the workspace into azurerm without recreating it: a `removed` block (with `destroy = false`) for the `azapi_resource` and an `import` block for the `azurerm_databricks_workspace`. Recreating it would lose the workspace and everything in it.
