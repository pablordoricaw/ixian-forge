# Microsoft Foundry: the first external model provider behind the Unity
# Gateway (ADR-0007, issue #16). The workspace root puts a model provider
# service and a model service in front of it.

# The Foundry resource is a Cognitive Services account of kind AIServices. It
# goes through the ARM API because azurerm_cognitive_account reads both access
# keys into state even with key auth off. azapi stores only the
# response_export_values, and there are none, so no key ever lands in state.
# Key auth is off (disableLocalAuth), so the only way in is Entra ID: the
# Unity Gateway reaches it through the Unity Catalog service credential below.
resource "azapi_resource" "foundry" {
  type      = "Microsoft.CognitiveServices/accounts@2026-09-01"
  name      = "aif-ixian-forge"
  parent_id = azurerm_resource_group.platform.id
  location  = azurerm_resource_group.platform.location
  tags      = local.tags

  body = {
    kind = "AIServices"
    sku = {
      name = "S0"
    }
    properties = {
      # Entra ID auth needs a custom subdomain. It is globally unique, and the
      # workspace root builds the model provider service's base_url from it.
      customSubDomainName = "aif-ixian-forge"
      disableLocalAuth    = true
    }
  }

  response_export_values = []
}

# The models the Unity Gateway can reach in Foundry, each a Smart Routing
# candidate. Each deployment is named after its model, because the model
# provider service's targets name deployments. The gpt-6.2 models aren't offered
# in East US 2 yet (checked 2026-12-12), so these are the newest that are. A new
# model version changes what Smart Routing picks, so versions are bumped here,
# never automatically.
locals {
  foundry_models = {
    "gpt-6.1-sol" = "2026-09-29"
    "gpt-6-astra" = "2026-09-03"
    "gpt-6-luna"  = "2026-09-22"
  }
}

# Capacity is in thousands of tokens per minute: all of the 250K GlobalStandard
# quota East US 2 gives this subscription for each model. At 100K, one Codex
# session with a subagent hit the limit: it sent 154K input tokens in a minute
# (#16). Going higher needs a quota increase from Azure first.
resource "azurerm_cognitive_deployment" "models" {
  for_each = local.foundry_models

  name                   = each.key
  cognitive_account_id   = azapi_resource.foundry.id
  version_upgrade_option = "NoAutoUpgrade"

  model {
    format  = "OpenAI"
    name    = each.key
    version = each.value
  }

  sku {
    name     = "GlobalStandard"
    capacity = 250
  }
}

# The identity behind the Unity Catalog service credential the workspace root
# creates. The model provider service calls Foundry as this identity, so no API
# key exists anywhere.
resource "azurerm_databricks_access_connector" "foundry" {
  name                = "ac-ixian-forge-foundry"
  resource_group_name = azurerm_resource_group.platform.name
  location            = azurerm_resource_group.platform.location
  tags                = local.tags

  identity {
    type = "SystemAssigned"
  }
}

# Cognitive Services OpenAI User can call the model deployments and nothing
# else: it can't list keys or change the account.
resource "azurerm_role_assignment" "foundry_inference" {
  scope                = azapi_resource.foundry.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_databricks_access_connector.foundry.identity[0].principal_id
  principal_type       = "ServicePrincipal"
}
