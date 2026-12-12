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

# The one model the Unity Gateway can reach in Foundry, named after the model
# so the model provider service's target can name it. A new model version
# changes what Smart Routing picks, so it is bumped here, never automatically.
# Capacity is in thousands of tokens per minute: 100K of the 250K GlobalStandard
# quota East US 2 gives this subscription.
resource "azurerm_cognitive_deployment" "model" {
  name                   = "gpt-6.1-sol"
  cognitive_account_id   = azapi_resource.foundry.id
  version_upgrade_option = "NoAutoUpgrade"

  model {
    format  = "OpenAI"
    name    = "gpt-6.1-sol"
    version = "2026-09-29"
  }

  sku {
    name     = "GlobalStandard"
    capacity = 100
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
