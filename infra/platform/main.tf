# The subscription comes from ARM_SUBSCRIPTION_ID (the mise tasks set it from
# `az account show`), so no subscription id is committed.
provider "azurerm" {
  features {}
}

provider "azapi" {}

locals {
  tags = {
    project    = "ixian-forge"
    managed-by = "terraform"
    repo       = "ixian-forge"
  }
}

# The platform root fully owns this group (ADR-0001). Terraform state lives
# in its own group (bootstrap), so destroying this one never takes state.
resource "azurerm_resource_group" "platform" {
  name     = "rg-ixian-forge-${var.location}"
  location = var.location
  tags     = local.tags
}

# Serverless-only workspace (ADR-0001). azurerm_databricks_workspace has no
# compute-mode argument, so it goes through the ARM API. With computeMode =
# Serverless there is no VNet, no managed resource group and Databricks-managed
# default storage; the API rejects classic-only properties. The first workspace
# in the tenant also creates the Databricks account, and Unity Catalog assigns
# the region's metastore to it automatically.
resource "azapi_resource" "workspace" {
  type      = "Microsoft.Databricks/workspaces@2026-01-01"
  name      = "adb-ixian-forge"
  parent_id = azurerm_resource_group.platform.id
  location  = azurerm_resource_group.platform.location
  tags      = local.tags

  body = {
    sku = {
      name = "premium"
    }
    properties = {
      computeMode = "Serverless"
    }
  }

  response_export_values = ["properties.workspaceUrl", "properties.workspaceId"]
}
