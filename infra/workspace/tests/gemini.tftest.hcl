# Plan-time checks of the gemini module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "databricks" {}

variables {
  schema            = "adb_ixian_forge.models"
  gemini_project_id = "ixian-forge-gemini"
  operator          = "operator@example.com"
}

run "gemini_comes_from_the_operators_google_cloud_project" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.parent == "schemas/adb_ixian_forge.models"
    error_message = "The Gemini Enterprise provider service lives in adb_ixian_forge.models."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.config.provider_type == "EXTERNAL_MODEL_PROVIDER_TYPE_GEMINI_ENTERPRISE"
    error_message = "The provider service must be a Gemini Enterprise one: the provider type can't be changed after creation."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.config.gemini_enterprise.direct.project_id == "ixian-forge-gemini"
    error_message = "The provider service must call the Google Cloud project the gcp root creates."
  }

  # Gemini 4 Hydrogen is served only from global, us and eu. Whether the
  # provider service takes global is what issue #17 finds out.
  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.config.gemini_enterprise.direct.region == "global"
    error_message = "The provider service must use the global endpoint, which Gemini 4 Hydrogen needs."
  }
}

# ADR-0007: the key never goes in a committed file or in Terraform state. It is
# created by hand as a Unity Catalog secret, and the provider service only
# names it.
run "the_api_key_is_only_a_reference_to_a_unity_catalog_secret" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.config.gemini_enterprise.direct.api_key.secret_reference.name == "secrets/adb_ixian_forge.models.gemini_enterprise_api_key"
    error_message = "The API key must come from the adb_ixian_forge.models.gemini_enterprise_api_key secret."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.config.gemini_enterprise.direct.service_credential == null
    error_message = "Service credentials work only on GCP-hosted workspaces: from Azure the provider service takes an API key."
  }
}

run "the_provider_service_exposes_only_gemini_4_hydrogen" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini_enterprise.config.allow_all_targets == false
    error_message = "The provider service must list its models: allow_all_targets would let any Gemini model through unreviewed."
  }

  assert {
    condition = (
      length(databricks_ai_gateway_model_provider_service.gemini_enterprise.config.targets) == 1
      && databricks_ai_gateway_model_provider_service.gemini_enterprise.config.targets[0].model == "gemini-4-hydrogen"
    )
    error_message = "The provider service's only target is gemini-4-hydrogen."
  }

  # Claude Code calls models through the Anthropic Messages API.
  assert {
    condition     = contains(databricks_ai_gateway_model_provider_service.gemini_enterprise.config.targets[0].native_api_types, "anthropic/v1/messages")
    error_message = "The target must be served through the Anthropic Messages API, which Claude Code needs."
  }

  assert {
    condition = alltrue([
      for forward in [
        databricks_ai_gateway_model_provider_service.gemini_enterprise.config.forward_headers,
        databricks_ai_gateway_model_provider_service.gemini_enterprise.config.forward_query_parameters,
        databricks_ai_gateway_model_provider_service.gemini_enterprise.config.forward_unmanaged_paths,
      ] : forward != true
    ])
    error_message = "The provider service must not forward headers, query parameters or unmanaged paths to Google."
  }
}

# Smart Routing ignores fallbacks, so the model service Claude Code routes to has
# exactly one destination.
run "the_model_service_has_exactly_one_destination" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition     = databricks_ai_gateway_model_service.gemini_4_hydrogen.parent == "schemas/adb_ixian_forge.models"
    error_message = "The Gemini model service lives in adb_ixian_forge.models."
  }

  assert {
    condition     = databricks_ai_gateway_model_service.gemini_4_hydrogen.model_service_id == "gemini_4_hydrogen"
    error_message = "The model service is adb_ixian_forge.models.gemini_4_hydrogen, the name the Coding Agent Configuration uses."
  }

  assert {
    condition = (
      length(databricks_ai_gateway_model_service.gemini_4_hydrogen.config.routing.destinations) == 1
      && databricks_ai_gateway_model_service.gemini_4_hydrogen.config.routing.destinations[0].destination_type == "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL"
      && databricks_ai_gateway_model_service.gemini_4_hydrogen.config.routing.destinations[0].external_model_config.model_provider_service == "model-provider-services/adb_ixian_forge.models.gemini_enterprise"
      && databricks_ai_gateway_model_service.gemini_4_hydrogen.config.routing.destinations[0].external_model_config.target.model == "gemini-4-hydrogen"
    )
    error_message = "The model service's one destination must be gemini-4-hydrogen through the Gemini Enterprise provider service."
  }

  assert {
    condition     = databricks_ai_gateway_model_service.gemini_4_hydrogen.config.routing.fallback == null
    error_message = "The model service must have no fallback: Smart Routing ignores it."
  }
}

# Smart Routing fails at launch unless the Operator holds EXECUTE on every
# candidate, and the model service runs as its owner against the provider
# service.
run "the_operator_holds_execute_on_both_services" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition = (
      databricks_grant.gemini_enterprise_execute.model_provider_service == "adb_ixian_forge.models.gemini_enterprise"
      && databricks_grant.gemini_enterprise_execute.principal == "operator@example.com"
      && databricks_grant.gemini_enterprise_execute.privileges == toset(["EXECUTE"])
    )
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on the Gemini Enterprise provider service."
  }

  assert {
    condition = (
      databricks_grant.gemini_4_hydrogen_execute.model_service == "adb_ixian_forge.models.gemini_4_hydrogen"
      && databricks_grant.gemini_4_hydrogen_execute.principal == "operator@example.com"
      && databricks_grant.gemini_4_hydrogen_execute.privileges == toset(["EXECUTE"])
    )
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on the Gemini model service."
  }
}

run "a_project_id_google_would_refuse_fails_the_plan" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  variables {
    gemini_project_id = "Not_A_Project"
  }

  expect_failures = [var.gemini_project_id]
}
