# Gemini Enterprise behind the Unity Gateway (ADR-0007, issue #17): a model
# provider service that calls Vertex AI in the gcp root's project, and one model
# service per Gemini 4 model on top of it.

locals {
  # Every Gemini 4 model Google publishes (checked 2026-12-26: Helium isn't
  # available yet). Each is both a target of the provider service and the id of
  # its model service.
  models = ["gemini-4-argon", "gemini-4-carbon", "gemini-4-hydrogen", "gemini-4-neon"]
}

# The model provider service. From an Azure workspace it can't use a service
# credential, which needs a GCP-hosted workspace. Its api_key field takes a
# Google service account JSON key: with an API key, every request fails (#17).
# The Operator stores the key by hand as a Unity Catalog secret and this only
# names it, so the key stays out of Terraform state (infra/README.md, "Gemini
# Enterprise").
#
# All of the models are served from the global endpoint and the us and eu
# multi-regions; Hydrogen, Carbon and Neon have no single region such as
# us-central1.
#
# Only the reviewed models are targets. Query parameters are forwarded to
# Google, unlike in the other provider modules, because streaming needs one;
# headers and paths Unity Gateway doesn't manage are not.
resource "databricks_ai_gateway_model_provider_service" "gemini" {
  parent                    = "schemas/${var.schema}"
  model_provider_service_id = "gemini_enterprise"
  comment                   = "Gemini models from Vertex AI in the Operator's Google Cloud project."

  config = {
    provider_type = "EXTERNAL_MODEL_PROVIDER_TYPE_GEMINI_ENTERPRISE"

    gemini_enterprise = {
      direct = {
        project_id = var.gemini_project_id
        region     = "global"
        api_key = {
          secret_reference = {
            name = "secrets/${var.schema}.gemini_enterprise_api_key"
          }
        }
      }
    }

    allow_all_targets       = false
    forward_headers         = false
    forward_unmanaged_paths = false

    # Pi asks for server-sent events with ?alt=sse. Without it Google streams a
    # JSON array, which Pi can't read (#17). There is no setting for a single
    # parameter: it's all or none.
    forward_query_parameters = true

    # The docs don't name Gemini's API types. The first is ug's name for it
    # (ucode/constants.py in unity-gateway); the second, which Pi uses for every
    # request, comes from the gateway's own error when it isn't listed.
    targets = [for model in local.models : {
      model            = model
      native_api_types = ["gemini/v1/generateContent", "gemini/v1/streamGenerateContent"]
    }]
  }
}

# The model services: adb_ixian_forge.models.<id>. Each has exactly one
# destination and no fallback, like the other providers' model services.
resource "databricks_ai_gateway_model_service" "models" {
  for_each = toset(local.models)

  parent           = "schemas/${var.schema}"
  model_service_id = each.value
  comment          = "Google ${each.value} through Gemini Enterprise."

  config = {
    routing = {
      destinations = [{
        name               = "gemini"
        destination_type   = "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL"
        traffic_percentage = 100
        external_model_config = {
          model_provider_service = databricks_ai_gateway_model_provider_service.gemini.name
          target = {
            model = each.value
          }
        }
      }]
    }
  }
}

# The Operator owns the services as their creator; the explicit grants keep
# EXECUTE if ownership moves. The foundry module grants USE CATALOG and USE
# SCHEMA on the parents.
resource "databricks_grant" "model_provider_service_execute" {
  model_provider_service = databricks_ai_gateway_model_provider_service.gemini.name
  principal              = var.operator
  privileges             = ["EXECUTE"]
}

resource "databricks_grant" "model_service_execute" {
  for_each = databricks_ai_gateway_model_service.models

  model_service = each.value.name
  principal     = var.operator
  privileges    = ["EXECUTE"]
}
