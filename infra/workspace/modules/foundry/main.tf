# Microsoft Foundry behind the Unity Gateway (ADR-0007, issue #16): a model
# provider service that reaches the Foundry resource in the platform root with
# no API key, and a model service on top of it that Smart Routing can pick.

locals {
  # The deployment name in the platform root's Foundry resource, which is the
  # model's own name.
  deployment = "gpt-6.1-sol"
}

# The Unity Catalog service credential the model provider service calls Foundry
# with. It is the access connector's system-assigned managed identity, which
# the platform root gives Cognitive Services OpenAI User on the Foundry
# resource. Its creator, the Operator, owns it and so holds the ACCESS the
# model provider service's creator needs.
resource "databricks_credential" "foundry" {
  name    = "ac-ixian-forge-foundry"
  purpose = "SERVICE"
  comment = "Microsoft Foundry for the Unity Gateway, as the ac-ixian-forge-foundry managed identity."

  azure_managed_identity {
    access_connector_id = var.access_connector_id
  }
}

# The model provider service. It authenticates with the service credential
# only, so it holds no key, and a service can't switch to key auth later.
#
# base_url is required even with a service credential. The docs don't give its
# format for Foundry (issue #15); this is the resource's OpenAI v1 endpoint,
# where Foundry serves OpenAI models by deployment name. The live test in #16
# confirms it.
#
# Only the reviewed deployment is a target, and nothing is forwarded to Foundry
# beyond the requests Unity Gateway understands.
resource "databricks_ai_gateway_model_provider_service" "foundry" {
  parent                    = "schemas/${var.schema}"
  model_provider_service_id = "foundry"
  comment                   = "Microsoft Foundry (aif-ixian-forge), keyless through the ac-ixian-forge-foundry service credential."

  config = {
    provider_type = "EXTERNAL_MODEL_PROVIDER_TYPE_MICROSOFT_FOUNDRY"

    microsoft_foundry = {
      direct = {
        base_url = "https://aif-ixian-forge.openai.azure.com/openai/v1"
        service_credential = {
          name = "credentials/${databricks_credential.foundry.name}"
        }
      }
    }

    allow_all_targets        = false
    forward_headers          = false
    forward_query_parameters = false
    forward_unmanaged_paths  = false

    # The deployment name in the platform root. Unity Gateway translates other
    # APIs, such as the Anthropic Messages API Claude Code speaks, to these.
    targets = [{
      model            = local.deployment
      native_api_types = ["openai/v1/responses", "openai/v1/chat/completions"]
    }]
  }
}

# The model service Smart Routing picks: adb_ixian_forge.models.gpt-6-1-sol in
# the Coding Agent Configuration (periods aren't allowed in the id). Smart
# Routing ignores fallbacks, so it has exactly one destination and none.
resource "databricks_ai_gateway_model_service" "model" {
  parent           = "schemas/${var.schema}"
  model_service_id = "gpt-6-1-sol"
  comment          = "OpenAI gpt-6.1-sol in Microsoft Foundry, a Smart Routing candidate for Claude Code."

  config = {
    routing = {
      destinations = [{
        name               = "foundry"
        destination_type   = "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL"
        traffic_percentage = 100
        external_model_config = {
          model_provider_service = databricks_ai_gateway_model_provider_service.foundry.name
          target = {
            model = local.deployment
          }
        }
      }]
    }
  }
}

# Smart Routing fails at launch without EXECUTE on every candidate, and
# agents:publish checks it. The Operator owns both services as their creator;
# the explicit grants keep EXECUTE if ownership moves. Unlike system.ai, no
# account users grant opens them to everyone (ADR-0007).
resource "databricks_grant" "model_provider_service_execute" {
  model_provider_service = databricks_ai_gateway_model_provider_service.foundry.name
  principal              = var.operator
  privileges             = ["EXECUTE"]
}

resource "databricks_grant" "model_service_execute" {
  model_service = databricks_ai_gateway_model_service.model.name
  principal     = var.operator
  privileges    = ["EXECUTE"]
}
