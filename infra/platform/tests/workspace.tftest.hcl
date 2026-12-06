# Plan-time checks of the platform root against mock providers.
# terraform test keeps its own in-memory state, so these never touch the
# remote backend or Azure.

mock_provider "azurerm" {}
mock_provider "azapi" {}

run "platform_resource_group_is_named_placed_and_tagged" {
  command = plan

  assert {
    condition     = azurerm_resource_group.platform.name == "rg-ixian-forge-eastus2"
    error_message = "Platform resource group must be rg-ixian-forge-eastus2."
  }

  assert {
    condition     = azurerm_resource_group.platform.location == "eastus2"
    error_message = "Platform resource group must be in eastus2."
  }

  assert {
    condition = azurerm_resource_group.platform.tags == tomap({
      project    = "ixian-forge"
      managed-by = "terraform"
      repo       = "ixian-forge"
    })
    error_message = "Platform resource group must carry the project tags."
  }
}

run "workspace_is_serverless_only_in_the_platform_group" {
  command = plan

  override_resource {
    target          = azurerm_resource_group.platform
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2"
    }
  }

  assert {
    condition     = azapi_resource.workspace.type == "Microsoft.Databricks/workspaces@2026-01-01"
    error_message = "The workspace must be an ARM Microsoft.Databricks/workspaces resource."
  }

  assert {
    condition     = azapi_resource.workspace.name == "adb-ixian-forge"
    error_message = "The workspace must be named adb-ixian-forge."
  }

  assert {
    condition     = azapi_resource.workspace.parent_id == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2"
    error_message = "The workspace must live in the platform resource group."
  }

  assert {
    condition     = azapi_resource.workspace.location == "eastus2"
    error_message = "The workspace must be in eastus2."
  }

  assert {
    condition     = azapi_resource.workspace.body.properties.computeMode == "Serverless"
    error_message = "The workspace must be serverless-only (ADR-0001)."
  }

  assert {
    condition     = azapi_resource.workspace.body.sku.name == "premium"
    error_message = "The workspace must be on the premium SKU, which Unity Catalog needs."
  }

  assert {
    condition = azapi_resource.workspace.tags == tomap({
      project    = "ixian-forge"
      managed-by = "terraform"
      repo       = "ixian-forge"
    })
    error_message = "The workspace must carry the project tags."
  }
}

run "workspace_url_is_a_root_output" {
  command = plan

  override_resource {
    target          = azapi_resource.workspace
    override_during = plan
    values = {
      output = {
        properties = {
          workspaceUrl = "adb-1234567890123456.7.azuredatabricks.net"
          workspaceId  = "1234567890123456"
        }
      }
    }
  }

  assert {
    condition     = output.workspace_url == "https://adb-1234567890123456.7.azuredatabricks.net"
    error_message = "workspace_url must be the workspace's https URL, so the Operator can open it."
  }
}
