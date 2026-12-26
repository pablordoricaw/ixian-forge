# Plan-time checks of the Microsoft Foundry resources in the platform root
# against mock providers (issue #16, ADR-0007). terraform test keeps its own
# in-memory state, so these never touch the remote backend or Azure.

mock_provider "azurerm" {}
mock_provider "azapi" {}

run "foundry_is_a_keyless_ai_services_account_next_to_the_workspace" {
  command = plan

  override_resource {
    target          = azurerm_resource_group.platform
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2"
    }
  }

  assert {
    condition     = azapi_resource.foundry.type == "Microsoft.CognitiveServices/accounts@2026-09-01"
    error_message = "The Foundry resource must be an ARM Microsoft.CognitiveServices/accounts resource."
  }

  assert {
    condition     = azapi_resource.foundry.body.kind == "AIServices"
    error_message = "A Microsoft Foundry resource is a Cognitive Services account of kind AIServices."
  }

  assert {
    condition     = azapi_resource.foundry.parent_id == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2" && azapi_resource.foundry.location == "eastus2"
    error_message = "The Foundry resource must live in rg-ixian-forge-eastus2, next to the workspace."
  }

  # Keyless: the Unity Gateway reaches Foundry through a Unity Catalog service
  # credential, so key auth is off and no key is ever handed out.
  assert {
    condition     = azapi_resource.foundry.body.properties.disableLocalAuth == true
    error_message = "Key auth must be off on the Foundry resource: only Entra ID may call it."
  }

  # Entra ID auth needs a custom subdomain, and the model provider service's
  # base_url is built from it.
  assert {
    condition     = azapi_resource.foundry.body.properties.customSubDomainName == "aif-ixian-forge"
    error_message = "The Foundry resource's custom subdomain must be aif-ixian-forge."
  }

  # azapi stores only what response_export_values names. Exporting keys would
  # put them in state.
  assert {
    condition     = length(azapi_resource.foundry.response_export_values) == 0
    error_message = "The Foundry resource must export nothing from the ARM response, so no key can reach state."
  }

  assert {
    condition = azapi_resource.foundry.tags == tomap({
      project    = "ixian-forge"
      managed-by = "terraform"
      repo       = "ixian-forge"
    })
    error_message = "The Foundry resource must carry the project tags."
  }
}

run "foundry_serves_three_pinned_openai_models" {
  command = plan

  override_resource {
    target          = azapi_resource.foundry
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2/providers/Microsoft.CognitiveServices/accounts/aif-ixian-forge"
    }
  }

  # Each deployment is named after its model, because the model provider
  # service's targets name deployments. The gpt-6.2 models aren't offered in
  # East US 2 yet (checked 2026-12-12), so these are the newest that are.
  assert {
    condition = {
      for name, deployment in azurerm_cognitive_deployment.models :
      name => "${deployment.model[0].format}/${deployment.model[0].name}@${deployment.model[0].version}"
      } == {
      "gpt-6.1-sol" = "OpenAI/gpt-6.1-sol@2026-09-29"
      "gpt-6-astra" = "OpenAI/gpt-6-astra@2026-09-03"
      "gpt-6-luna"  = "OpenAI/gpt-6-luna@2026-09-22"
    }
    error_message = "Foundry must serve exactly gpt-6.1-sol (2026-09-29), gpt-6-astra (2026-09-03) and gpt-6-luna (2026-09-22), each deployment named after its model."
  }

  assert {
    condition = alltrue([
      for deployment in azurerm_cognitive_deployment.models :
      deployment.cognitive_account_id == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2/providers/Microsoft.CognitiveServices/accounts/aif-ixian-forge"
    ])
    error_message = "Every deployment must live on the Foundry resource."
  }

  # A new model version changes what Smart Routing picks, so it is a reviewed
  # change in code, never an automatic upgrade.
  assert {
    condition     = alltrue([for deployment in azurerm_cognitive_deployment.models : deployment.version_upgrade_option == "NoAutoUpgrade"])
    error_message = "No model version may upgrade automatically."
  }

  # Pay per token. GlobalStandard has the larger quota in East US 2.
  assert {
    condition     = alltrue([for deployment in azurerm_cognitive_deployment.models : deployment.sku[0].name == "GlobalStandard"])
    error_message = "Every deployment must be pay-per-token GlobalStandard."
  }

  # One Codex session with a subagent went over 100K tokens a minute (#16).
  assert {
    condition     = alltrue([for deployment in azurerm_cognitive_deployment.models : deployment.sku[0].capacity == 250])
    error_message = "Every deployment must have the full 250K tokens a minute of quota."
  }
}

run "the_unity_catalog_service_credential_identity_can_call_the_model" {
  command = plan

  override_resource {
    target          = azapi_resource.foundry
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2/providers/Microsoft.CognitiveServices/accounts/aif-ixian-forge"
    }
  }

  override_resource {
    target          = azurerm_databricks_access_connector.foundry
    override_during = plan
    values = {
      identity = {
        principal_id = "11111111-1111-1111-1111-111111111111"
      }
    }
  }

  assert {
    condition     = azurerm_databricks_access_connector.foundry.name == "ac-ixian-forge-foundry"
    error_message = "The access connector must be named ac-ixian-forge-foundry."
  }

  assert {
    condition     = azurerm_databricks_access_connector.foundry.resource_group_name == "rg-ixian-forge-eastus2" && azurerm_databricks_access_connector.foundry.location == "eastus2"
    error_message = "The access connector must live in rg-ixian-forge-eastus2, next to the workspace."
  }

  # A system-assigned identity lives and dies with the connector: no secret,
  # nothing to rotate.
  assert {
    condition     = azurerm_databricks_access_connector.foundry.identity[0].type == "SystemAssigned"
    error_message = "The access connector must use a system-assigned managed identity."
  }

  # Inference on the model deployments, and nothing else: no keys, no
  # management of the account.
  assert {
    condition     = azurerm_role_assignment.foundry_inference.role_definition_name == "Cognitive Services OpenAI User"
    error_message = "The access connector's identity must hold Cognitive Services OpenAI User, which can call the model and nothing more."
  }

  assert {
    condition     = azurerm_role_assignment.foundry_inference.scope == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2/providers/Microsoft.CognitiveServices/accounts/aif-ixian-forge"
    error_message = "The role must be scoped to the Foundry resource, not the group or subscription."
  }

  assert {
    condition     = azurerm_role_assignment.foundry_inference.principal_id == "11111111-1111-1111-1111-111111111111"
    error_message = "The role must go to the access connector's managed identity."
  }

  assert {
    condition     = azurerm_role_assignment.foundry_inference.principal_type == "ServicePrincipal"
    error_message = "The role's principal is the access connector's identity, a service principal."
  }
}
