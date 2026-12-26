# Plan-time checks of the anthropic module against a mock provider (issue #16).
# terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "databricks" {}

variables {
  schema   = "adb_ixian_forge.models"
  operator = "operator@example.com"
}

run "the_model_provider_service_relays_the_callers_subscription" {
  command = plan

  module {
    source = "./modules/anthropic"
  }

  assert {
    condition = (
      databricks_ai_gateway_model_provider_service.anthropic.parent == "schemas/adb_ixian_forge.models" &&
      databricks_ai_gateway_model_provider_service.anthropic.model_provider_service_id == "anthropic_subscription"
    )
    error_message = "The model provider service must be adb_ixian_forge.models.anthropic_subscription."
  }

  # Relayed, not direct: direct auth stores an API key.
  assert {
    condition = (
      databricks_ai_gateway_model_provider_service.anthropic.config.provider_type == "EXTERNAL_MODEL_PROVIDER_TYPE_ANTHROPIC" &&
      databricks_ai_gateway_model_provider_service.anthropic.config.anthropic.relayed != null &&
      databricks_ai_gateway_model_provider_service.anthropic.config.anthropic.direct == null
    )
    error_message = "The model provider service must relay the caller's Claude login and hold no API key."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.anthropic.config.allow_all_targets == false
    error_message = "The model provider service must not allow every Anthropic model."
  }

  assert {
    condition     = toset([for target in databricks_ai_gateway_model_provider_service.anthropic.config.targets : target.model]) == toset(["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"])
    error_message = "The targets must be exactly claude-opus-5-6, claude-sonnet-5-6 and claude-haiku-5-5."
  }

  # The API Claude Code speaks.
  assert {
    condition     = alltrue([for target in databricks_ai_gateway_model_provider_service.anthropic.config.targets : target.native_api_types == tolist(["anthropic/v1/messages"])])
    error_message = "Every target must speak the Anthropic Messages API."
  }

  assert {
    condition = (
      databricks_ai_gateway_model_provider_service.anthropic.config.forward_headers != true &&
      databricks_ai_gateway_model_provider_service.anthropic.config.forward_query_parameters != true &&
      databricks_ai_gateway_model_provider_service.anthropic.config.forward_unmanaged_paths != true
    )
    error_message = "The model provider service must forward no headers, query parameters or unmanaged paths to Anthropic."
  }
}

run "each_model_service_routes_to_one_claude_model" {
  command = plan

  override_resource {
    target          = databricks_ai_gateway_model_provider_service.anthropic
    override_during = plan
    values = {
      name = "model-provider-services/adb_ixian_forge.models.anthropic_subscription"
    }
  }

  module {
    source = "./modules/anthropic"
  }

  # The names in agents/coding-agent-config.json.
  assert {
    condition     = toset([for service in databricks_ai_gateway_model_service.models : "${service.parent}.${service.model_service_id}"]) == toset(["schemas/adb_ixian_forge.models.claude-opus-5-6", "schemas/adb_ixian_forge.models.claude-sonnet-5-6", "schemas/adb_ixian_forge.models.claude-haiku-5-5"])
    error_message = "There must be one model service per Claude model in adb_ixian_forge.models."
  }

  assert {
    condition = alltrue([
      for model, service in databricks_ai_gateway_model_service.models :
      length(service.config.routing.destinations) == 1 && service.config.routing.fallback == null &&
      service.config.routing.destinations[0].external_model_config.model_provider_service == "model-provider-services/adb_ixian_forge.models.anthropic_subscription" &&
      service.config.routing.destinations[0].external_model_config.target.model == model &&
      service.config.routing.destinations[0].traffic_percentage == 100
    ])
    error_message = "Every model service must send all its traffic to its own model behind anthropic_subscription, with no fallback."
  }

  assert {
    condition = toset(keys(databricks_grant.model_service_execute)) == toset(keys(databricks_ai_gateway_model_service.models)) && alltrue([
      for grant in databricks_grant.model_service_execute :
      grant.principal == "operator@example.com" && toset(grant.privileges) == toset(["EXECUTE"])
    ])
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on every model service."
  }
}

run "the_operator_holds_execute_on_the_anthropic_service" {
  command = plan

  override_resource {
    target          = databricks_ai_gateway_model_provider_service.anthropic
    override_during = plan
    values = {
      name = "model-provider-services/adb_ixian_forge.models.anthropic_subscription"
    }
  }

  module {
    source = "./modules/anthropic"
  }

  assert {
    condition = (
      databricks_grant.model_provider_service_execute.model_provider_service == "model-provider-services/adb_ixian_forge.models.anthropic_subscription" &&
      databricks_grant.model_provider_service_execute.principal == "operator@example.com" &&
      toset(databricks_grant.model_provider_service_execute.privileges) == toset(["EXECUTE"])
    )
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on the anthropic_subscription model provider service."
  }
}
