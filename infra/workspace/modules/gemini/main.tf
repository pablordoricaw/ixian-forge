# Gemini Enterprise behind the Unity Gateway (ADR-0007, issue #17): a model
# provider service that calls Vertex AI in the gcp root's project, and one model
# service on top of it with exactly one destination.

locals {
  # Gemini 4 Hydrogen is served from the global endpoint and the us and eu
  # multi-regions, never a single region such as us-central1. Whether the
  # provider service takes global is issue #17's open question: if it is
  # refused, try us.
  gemini_region = "global"
  gemini_model  = "gemini-4-hydrogen"

  # Claude Code calls every model through the Anthropic Messages API, so that
  # is the API the target is served through. Whether Unity Gateway translates
  # it to Gemini with tool use and streaming is what the live test in #16 and
  # #17 decides.
  claude_code_api_types = ["anthropic/v1/messages"]

  gemini_provider_service = "${var.schema}.gemini_enterprise"
  gemini_model_service    = "${var.schema}.gemini_4_hydrogen"

  # Created by hand, never in Terraform, so the key stays out of state
  # (infra/README.md, "Gemini Enterprise").
  gemini_api_key_secret = "${var.schema}.gemini_enterprise_api_key"
}

# Gemini Enterprise: Vertex AI in the gcp root's project. From an Azure
# workspace it takes only an API key (service credentials need a GCP-hosted
# workspace), held as a Unity Catalog secret the provider service names.
resource "databricks_ai_gateway_model_provider_service" "gemini_enterprise" {
  parent                    = "schemas/${var.schema}"
  model_provider_service_id = "gemini_enterprise"
  comment                   = "Gemini models from Vertex AI in the Operator's Google Cloud project (ADR-0007)."

  config = {
    provider_type = "EXTERNAL_MODEL_PROVIDER_TYPE_GEMINI_ENTERPRISE"

    gemini_enterprise = {
      direct = {
        project_id = var.gemini_project_id
        region     = local.gemini_region
        api_key = {
          secret_reference = {
            name = "secrets/${local.gemini_api_key_secret}"
          }
        }
      }
    }

    # Only the listed models are routable.
    allow_all_targets = false
    targets = [{
      model            = local.gemini_model
      native_api_types = local.claude_code_api_types
    }]

    forward_headers          = false
    forward_query_parameters = false
    forward_unmanaged_paths  = false
  }
}

resource "databricks_ai_gateway_model_service" "gemini_4_hydrogen" {
  parent           = "schemas/${var.schema}"
  model_service_id = "gemini_4_hydrogen"
  comment          = "Gemini 4 Hydrogen through Gemini Enterprise: a Smart Routing candidate for Claude Code."

  config = {
    routing = {
      destinations = [{
        name             = "gemini_enterprise"
        destination_type = "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL"
        external_model_config = {
          model_provider_service = "model-provider-services/${local.gemini_provider_service}"
          target = {
            model            = local.gemini_model
            native_api_types = local.claude_code_api_types
          }
        }
      }]
    }
  }

  # The destination names the provider service by its full name, which carries
  # no reference to the resource.
  depends_on = [databricks_ai_gateway_model_provider_service.gemini_enterprise]
}

# The Operator creates both services and so owns them, but Smart Routing and
# agents:publish check for EXECUTE itself. databricks_grant adds the one
# privilege and leaves any other grant on the service alone.
resource "databricks_grant" "gemini_enterprise_execute" {
  model_provider_service = local.gemini_provider_service
  principal              = var.operator
  privileges             = ["EXECUTE"]

  depends_on = [databricks_ai_gateway_model_provider_service.gemini_enterprise]
}

resource "databricks_grant" "gemini_4_hydrogen_execute" {
  model_service = local.gemini_model_service
  principal     = var.operator
  privileges    = ["EXECUTE"]

  depends_on = [databricks_ai_gateway_model_service.gemini_4_hydrogen]
}
