# Plan-time checks of the foundry module against a mock provider (issue #16,
# ADR-0007). terraform test keeps its own in-memory state, so these never touch
# the workspace.

mock_provider "databricks" {}

variables {
  access_connector_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2/providers/Microsoft.Databricks/accessConnectors/ac-ixian-forge-foundry"
  schema              = "adb_ixian_forge.models"
  operator            = "operator@example.com"
}

run "the_service_credential_is_the_access_connector_identity" {
  command = plan

  module {
    source = "./modules/foundry"
  }

  assert {
    condition     = databricks_credential.foundry.name == "ac-ixian-forge-foundry"
    error_message = "The service credential must be named after its access connector, ac-ixian-forge-foundry."
  }

  # A service credential, not a storage credential: it lets Unity Gateway call
  # a cloud service as the access connector's managed identity.
  assert {
    condition     = databricks_credential.foundry.purpose == "SERVICE"
    error_message = "The credential must be a Unity Catalog service credential."
  }

  assert {
    condition     = databricks_credential.foundry.azure_managed_identity[0].access_connector_id == var.access_connector_id
    error_message = "The service credential must use the ac-ixian-forge-foundry access connector's managed identity."
  }
}

run "the_model_provider_service_reaches_foundry_with_no_key" {
  command = plan

  module {
    source = "./modules/foundry"
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.foundry.parent == "schemas/adb_ixian_forge.models"
    error_message = "The model provider service must live in adb_ixian_forge.models."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.foundry.model_provider_service_id == "foundry"
    error_message = "The model provider service must be named foundry."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.foundry.config.provider_type == "EXTERNAL_MODEL_PROVIDER_TYPE_MICROSOFT_FOUNDRY"
    error_message = "The model provider service must be a Microsoft Foundry provider."
  }

  # Keyless: the service credential is the only auth, and a service can't
  # switch between credential and key auth later.
  assert {
    condition     = databricks_ai_gateway_model_provider_service.foundry.config.microsoft_foundry.direct.service_credential.name == "credentials/ac-ixian-forge-foundry"
    error_message = "The model provider service must authenticate with the ac-ixian-forge-foundry service credential."
  }

  assert {
    condition = (
      databricks_ai_gateway_model_provider_service.foundry.config.microsoft_foundry.direct.api_key == null &&
      databricks_ai_gateway_model_provider_service.foundry.config.microsoft_foundry.direct.entra_service_principal == null
    )
    error_message = "The model provider service must hold no API key and no client secret."
  }

  # base_url is required even with a service credential.
  assert {
    condition     = databricks_ai_gateway_model_provider_service.foundry.config.microsoft_foundry.direct.base_url == "https://aif-ixian-forge.openai.azure.com/openai/v1"
    error_message = "base_url must be the aif-ixian-forge resource's OpenAI v1 endpoint."
  }

  # Only the reviewed deployment is routable, not every model in Foundry's catalog.
  assert {
    condition     = databricks_ai_gateway_model_provider_service.foundry.config.allow_all_targets == false
    error_message = "The model provider service must not allow all of Foundry's models."
  }

  assert {
    condition     = [for target in databricks_ai_gateway_model_provider_service.foundry.config.targets : target.model] == ["gpt-6.1-sol"]
    error_message = "The model provider service's only target must be the gpt-6.1-sol deployment."
  }

  assert {
    condition = (
      databricks_ai_gateway_model_provider_service.foundry.config.forward_headers != true &&
      databricks_ai_gateway_model_provider_service.foundry.config.forward_query_parameters != true &&
      databricks_ai_gateway_model_provider_service.foundry.config.forward_unmanaged_paths != true
    )
    error_message = "The model provider service must forward no headers, query parameters or unmanaged paths to Foundry."
  }
}

run "the_model_service_routes_to_one_foundry_model" {
  command = plan

  override_resource {
    target          = databricks_ai_gateway_model_provider_service.foundry
    override_during = plan
    values = {
      name = "model-provider-services/adb_ixian_forge.models.foundry"
    }
  }

  module {
    source = "./modules/foundry"
  }

  assert {
    condition     = databricks_ai_gateway_model_service.model.parent == "schemas/adb_ixian_forge.models"
    error_message = "The model service must live in adb_ixian_forge.models."
  }

  # The Smart Routing candidate in agents/coding-agent-config.json is
  # adb_ixian_forge.models.gpt-6-1-sol: periods aren't allowed in the id.
  assert {
    condition     = databricks_ai_gateway_model_service.model.model_service_id == "gpt-6-1-sol"
    error_message = "The model service must be named gpt-6-1-sol."
  }

  # Smart Routing ignores fallbacks: each candidate must resolve to exactly one model.
  assert {
    condition     = length(databricks_ai_gateway_model_service.model.config.routing.destinations) == 1
    error_message = "The model service must have exactly one destination: Smart Routing ignores the rest."
  }

  assert {
    condition     = databricks_ai_gateway_model_service.model.config.routing.fallback == null
    error_message = "The model service must have no fallback: Smart Routing ignores it."
  }

  assert {
    condition = (
      databricks_ai_gateway_model_service.model.config.routing.destinations[0].destination_type == "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL" &&
      databricks_ai_gateway_model_service.model.config.routing.destinations[0].external_model_config.model_provider_service == "model-provider-services/adb_ixian_forge.models.foundry" &&
      databricks_ai_gateway_model_service.model.config.routing.destinations[0].external_model_config.target.model == "gpt-6.1-sol"
    )
    error_message = "The model service's destination must be gpt-6.1-sol behind the foundry model provider service."
  }

  assert {
    condition     = databricks_ai_gateway_model_service.model.config.routing.destinations[0].traffic_percentage == 100
    error_message = "The model service's one destination must take all traffic."
  }
}

# Smart Routing fails at launch without EXECUTE on every candidate, and
# agents:publish refuses to publish without it. The Operator owns both services
# as their creator; the explicit grant keeps EXECUTE if ownership moves.
run "the_operator_holds_execute_on_both_services" {
  command = plan

  override_resource {
    target          = databricks_ai_gateway_model_provider_service.foundry
    override_during = plan
    values = {
      name = "model-provider-services/adb_ixian_forge.models.foundry"
    }
  }

  override_resource {
    target          = databricks_ai_gateway_model_service.model
    override_during = plan
    values = {
      name = "model-services/adb_ixian_forge.models.gpt-6-1-sol"
    }
  }

  module {
    source = "./modules/foundry"
  }

  assert {
    condition = (
      databricks_grant.model_provider_service_execute.model_provider_service == "model-provider-services/adb_ixian_forge.models.foundry" &&
      databricks_grant.model_provider_service_execute.principal == "operator@example.com" &&
      toset(databricks_grant.model_provider_service_execute.privileges) == toset(["EXECUTE"])
    )
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on the foundry model provider service."
  }

  assert {
    condition = (
      databricks_grant.model_service_execute.model_service == "model-services/adb_ixian_forge.models.gpt-6-1-sol" &&
      databricks_grant.model_service_execute.principal == "operator@example.com" &&
      toset(databricks_grant.model_service_execute.privileges) == toset(["EXECUTE"])
    )
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on the gpt-6-1-sol model service."
  }
}
