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
    condition     = databricks_ai_gateway_model_provider_service.gemini.parent == "schemas/adb_ixian_forge.models"
    error_message = "The Gemini Enterprise provider service lives in adb_ixian_forge.models."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.provider_type == "EXTERNAL_MODEL_PROVIDER_TYPE_GEMINI_ENTERPRISE"
    error_message = "The provider service must be a Gemini Enterprise one: the provider type can't be changed after creation."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.gemini_enterprise.direct.project_id == "ixian-forge-gemini"
    error_message = "The provider service must call the Google Cloud project the gcp root creates."
  }

  # Every Gemini 4 model is served from global.
  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.gemini_enterprise.direct.region == "global"
    error_message = "The provider service must use the global endpoint, which serves every Gemini 4 model."
  }
}

# ADR-0007: the key never goes in a committed file or in Terraform state. It is
# created by hand as a Unity Catalog secret, and the provider service only
# names it.
run "the_key_is_only_a_reference_to_a_unity_catalog_secret" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.gemini_enterprise.direct.api_key.secret_reference.name == "secrets/adb_ixian_forge.models.gemini_enterprise_api_key"
    error_message = "The service account key must come from the adb_ixian_forge.models.gemini_enterprise_api_key secret."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.gemini_enterprise.direct.service_credential == null
    error_message = "Service credentials work only on GCP-hosted workspaces: from Azure the provider service takes a service account key."
  }
}

run "the_provider_service_exposes_only_the_gemini_4_models" {
  command = plan

  module {
    source = "./modules/gemini"
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.model_provider_service_id == "gemini_enterprise"
    error_message = "The model provider service must be named gemini_enterprise."
  }

  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.allow_all_targets == false
    error_message = "The provider service must list its models: allow_all_targets would let any Gemini model through unreviewed."
  }

  assert {
    condition = toset([for target in databricks_ai_gateway_model_provider_service.gemini.config.targets : target.model]) == toset([
      "gemini-4-argon",
      "gemini-4-carbon",
      "gemini-4-hydrogen",
      "gemini-4-neon",
    ])
    error_message = "The provider service's targets must be exactly Gemini 4 Argon, Carbon, Hydrogen and Neon."
  }

  # Both of Gemini's APIs: Pi always streams, and the gateway refuses an API
  # type the target doesn't list.
  assert {
    condition = alltrue([
      for target in databricks_ai_gateway_model_provider_service.gemini.config.targets :
      target.native_api_types == tolist(["gemini/v1/generateContent", "gemini/v1/streamGenerateContent"])
    ])
    error_message = "Every target's native API types must be gemini/v1/generateContent and gemini/v1/streamGenerateContent."
  }

  # Pi asks for server-sent events with ?alt=sse and can't read the JSON array
  # Google streams without it.
  assert {
    condition     = databricks_ai_gateway_model_provider_service.gemini.config.forward_query_parameters == true
    error_message = "The provider service must forward query parameters, or Google never sees the alt=sse that Pi's streaming needs."
  }

  assert {
    condition = (
      databricks_ai_gateway_model_provider_service.gemini.config.forward_headers != true &&
      databricks_ai_gateway_model_provider_service.gemini.config.forward_unmanaged_paths != true
    )
    error_message = "The provider service must forward no headers or unmanaged paths to Google."
  }
}

run "each_model_service_routes_to_one_gemini_model" {
  command = plan

  override_resource {
    target          = databricks_ai_gateway_model_provider_service.gemini
    override_during = plan
    values = {
      name = "model-provider-services/adb_ixian_forge.models.gemini_enterprise"
    }
  }

  module {
    source = "./modules/gemini"
  }

  assert {
    condition = {
      for model, service in databricks_ai_gateway_model_service.models :
      model => service.model_service_id
      } == {
      "gemini-4-argon"    = "gemini-4-argon"
      "gemini-4-carbon"   = "gemini-4-carbon"
      "gemini-4-hydrogen" = "gemini-4-hydrogen"
      "gemini-4-neon"     = "gemini-4-neon"
    }
    error_message = "There must be one model service per Gemini 4 model, named after it."
  }

  assert {
    condition     = alltrue([for service in databricks_ai_gateway_model_service.models : service.parent == "schemas/adb_ixian_forge.models"])
    error_message = "Every model service must live in adb_ixian_forge.models."
  }

  assert {
    condition = alltrue([
      for service in databricks_ai_gateway_model_service.models :
      length(service.config.routing.destinations) == 1 && service.config.routing.fallback == null
    ])
    error_message = "Every model service must have exactly one destination and no fallback."
  }

  assert {
    condition = alltrue([
      for model, service in databricks_ai_gateway_model_service.models :
      service.config.routing.destinations[0].destination_type == "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL" &&
      service.config.routing.destinations[0].external_model_config.model_provider_service == "model-provider-services/adb_ixian_forge.models.gemini_enterprise" &&
      service.config.routing.destinations[0].external_model_config.target.model == model &&
      service.config.routing.destinations[0].traffic_percentage == 100
    ])
    error_message = "Every model service must send all its traffic to its own model behind the gemini_enterprise model provider service."
  }
}

run "the_operator_holds_execute_on_every_gemini_service" {
  command = plan

  override_resource {
    target          = databricks_ai_gateway_model_provider_service.gemini
    override_during = plan
    values = {
      name = "model-provider-services/adb_ixian_forge.models.gemini_enterprise"
    }
  }

  module {
    source = "./modules/gemini"
  }

  assert {
    condition = (
      databricks_grant.model_provider_service_execute.model_provider_service == "model-provider-services/adb_ixian_forge.models.gemini_enterprise" &&
      databricks_grant.model_provider_service_execute.principal == "operator@example.com" &&
      toset(databricks_grant.model_provider_service_execute.privileges) == toset(["EXECUTE"])
    )
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on the gemini_enterprise model provider service."
  }

  assert {
    condition     = toset(keys(databricks_grant.model_service_execute)) == toset(keys(databricks_ai_gateway_model_service.models))
    error_message = "There must be one EXECUTE grant per model service."
  }

  assert {
    condition = alltrue([
      for grant in databricks_grant.model_service_execute :
      grant.principal == "operator@example.com" && toset(grant.privileges) == toset(["EXECUTE"])
    ])
    error_message = "The Operator must hold EXECUTE, and only EXECUTE, on every model service."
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
