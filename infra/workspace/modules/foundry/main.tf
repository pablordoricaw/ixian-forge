# Microsoft Foundry behind the Unity Gateway (ADR-0007, issue #16): a model
# provider service that reaches the Foundry resource in the platform root with
# no API key, and one model service per model on top of it, each a Smart
# Routing candidate.

locals {
  # The deployments in the platform root's Foundry resource, each named after
  # its model, and the model service in front of each: periods aren't allowed
  # in a model service id.
  deployments = {
    "gpt-6.1-sol" = "gpt-6-1-sol"
    "gpt-6-astra" = "gpt-6-astra"
    "gpt-6-luna"  = "gpt-6-luna"
  }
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
# format for Foundry (issue #15); this is the resource's Foundry endpoint with
# no path. With https://aif-ixian-forge.openai.azure.com/openai/v1, every
# request got a 404 "Resource not found" from Foundry, the same as for a
# doubled /openai/v1 path (#16).
#
# Only the reviewed deployments are targets, and nothing is forwarded to Foundry
# beyond the requests Unity Gateway understands.
resource "databricks_ai_gateway_model_provider_service" "foundry" {
  parent                    = "schemas/${var.schema}"
  model_provider_service_id = "microsoft_foundry"
  comment                   = "Microsoft Foundry (aif-ixian-forge), keyless through the ac-ixian-forge-foundry service credential."

  config = {
    provider_type = "EXTERNAL_MODEL_PROVIDER_TYPE_MICROSOFT_FOUNDRY"

    microsoft_foundry = {
      direct = {
        base_url = "https://aif-ixian-forge.services.ai.azure.com"
        service_credential = {
          name = "credentials/${databricks_credential.foundry.name}"
        }
      }
    }

    allow_all_targets        = false
    forward_headers          = false
    forward_query_parameters = false
    forward_unmanaged_paths  = false

    # Unity Gateway translates other APIs, such as the Anthropic Messages API
    # Claude Code speaks, to these.
    targets = [for deployment in keys(local.deployments) : {
      model            = deployment
      native_api_types = ["openai/v1/responses", "openai/v1/chat/completions"]
    }]
  }

  # A new id or parent replaces the service. The model services point at it,
  # so the new one must exist, and the model services move to it, before the
  # old one is deleted.
  lifecycle {
    create_before_destroy = true
  }
}

# The model services Smart Routing picks: adb_ixian_forge.models.<id> in the
# Coding Agent Configuration. Smart Routing ignores fallbacks, so each has
# exactly one destination and none.
resource "databricks_ai_gateway_model_service" "models" {
  for_each = local.deployments

  parent           = "schemas/${var.schema}"
  model_service_id = each.value
  comment          = "OpenAI ${each.key} in Microsoft Foundry, a Smart Routing candidate for Claude Code."

  config = {
    routing = {
      destinations = [{
        name               = "foundry"
        destination_type   = "DESTINATION_TYPE_EXTERNAL_FOUNDATION_MODEL"
        traffic_percentage = 100
        external_model_config = {
          model_provider_service = databricks_ai_gateway_model_provider_service.foundry.name
          target = {
            model = each.key
          }
        }
      }]
    }
  }
}

# Smart Routing fails at launch without EXECUTE on every candidate, and
# agents:publish checks it. The Operator owns the services as their creator;
# the explicit grants keep EXECUTE if ownership moves. Unlike system.ai, no
# account users grant opens them to everyone (ADR-0007).
resource "databricks_grant" "model_provider_service_execute" {
  model_provider_service = databricks_ai_gateway_model_provider_service.foundry.name
  principal              = var.operator
  privileges             = ["EXECUTE"]
}

resource "databricks_grant" "model_service_execute" {
  for_each = databricks_ai_gateway_model_service.models

  model_service = each.value.name
  principal     = var.operator
  privileges    = ["EXECUTE"]
}

# Querying a service also needs USE CATALOG and USE SCHEMA on its parents. The
# catalog's USE CATALOG comes from the workspace-local _workspace_users_ group,
# which Unity Gateway doesn't count: it refused the Operator for lacking USE
# CATALOG (#16). The Operator owns the schema, but the grant is explicit for
# the same reason.
resource "databricks_grant" "catalog_use" {
  catalog    = split(".", var.schema)[0]
  principal  = var.operator
  privileges = ["USE_CATALOG"]
}

resource "databricks_grant" "schema_use" {
  schema     = var.schema
  principal  = var.operator
  privileges = ["USE_SCHEMA"]
}
