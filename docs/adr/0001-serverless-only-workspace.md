# Serverless-only Databricks workspace

The Azure Databricks workspace is created as a serverless-only workspace (`computeMode = Serverless`) with Databricks-managed default storage and no VNet. Everything the setup needs (Sandboxes, Unity Gateway, Omnigent) is serverless or Databricks-hosted, so a VNet-injected workspace would add networking cost and upkeep (hub/spoke, firewall, back-end Private Link, private DNS) that nothing uses.

## Considered Options

- **VNet-injected classic workspace, modelled on the Databricks Terraform SRA**: rejected. Its value is controlling classic compute in the customer's network, and this setup has no classic compute.

## Consequences

- Classic clusters aren't available. If they are ever needed, they go in a second workspace rather than converting this one, which can't be done in place.
- `azurerm_databricks_workspace` has no compute-mode argument, so the workspace is created through the `azapi` provider (ADR-0004).
