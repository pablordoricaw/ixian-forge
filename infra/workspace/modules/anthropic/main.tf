# Anthropic behind the Unity Gateway, through the Operator's own Claude
# subscription (ADR-0007, #16). The system.ai Claude models return a 403 "Access to this
# model is disabled for your workspace", which only Databricks can lift.

locals {
  # The newest of each family; Haiku has no 5.6 (checked 2026-12-26). Each is
  # both a target of the provider service and the id of its model service.
  models = ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"]
}

# The model provider service relays the caller's Claude login: it stores no
# credential, and Anthropic bills each request to the caller's subscription and
# its limits. So it serves only requests that carry a Claude login, such as
# `ug claude`, and not a service principal like sp-cloud-agents.
#
# Only the reviewed models are targets, and nothing is forwarded to Anthropic
# beyond the requests Unity Gateway understands.
resource "databricks_ai_gateway_model_provider_service" "anthropic" {
  parent                    = "schemas/${var.schema}"
  model_provider_service_id = "anthropic_subscription"
  comment                   = "Anthropic, relayed through each caller's own Claude subscription. Stores no credential."

  config = {
    provider_type = "EXTERNAL_MODEL_PROVIDER_TYPE_ANTHROPIC"

    anthropic = {
      relayed = {}
    }

    allow_all_targets        = false
    forward_headers          = false
    forward_query_parameters = false
    forward_unmanaged_paths  = false

    targets = [for model in local.models : {
      model            = model
      native_api_types = ["anthropic/v1/messages"]
    }]
  }
}

# The model services Claude Code uses: adb_ixian_forge.models.<id> in the Coding
# Agent Configuration. `ug` finds the relay behind them and signs in with the
# caller's Claude subscription.
resource "databricks_ai_gateway_model_service" "models" {
  for_each = toset(local.models)

  parent           = "schemas/${var.schema}"
  model_service_id = each.value
  comment          = "Anthropic ${each.value} through each caller's own Claude subscription, for Claude Code."

  config = {
    routing = {
      destinations = [{
        name               = "anthropic"
        destination_type   = "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL"
        traffic_percentage = 100
        external_model_config = {
          model_provider_service = databricks_ai_gateway_model_provider_service.anthropic.name
          target = {
            model = each.value
          }
        }
      }]
    }
  }
}

resource "databricks_grant" "model_service_execute" {
  for_each = databricks_ai_gateway_model_service.models

  model_service = each.value.name
  principal     = var.operator
  privileges    = ["EXECUTE"]
}

# The Operator owns the services as their creator; the explicit grants keep
# EXECUTE if ownership moves. The foundry module grants USE CATALOG and USE
# SCHEMA on the parents.
resource "databricks_grant" "model_provider_service_execute" {
  model_provider_service = databricks_ai_gateway_model_provider_service.anthropic.name
  principal              = var.operator
  privileges             = ["EXECUTE"]
}
