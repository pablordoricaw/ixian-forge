# Plan-time checks of the workspace schemas module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "databricks" {}

run "the_agent_schemas_live_in_the_workspace_catalog" {
  command = plan

  module {
    source = "./modules/schemas"
  }

  assert {
    condition = alltrue([
      for schema in [databricks_schema.observability, databricks_schema.mcps, databricks_schema.skills, databricks_schema.models, databricks_schema.agent_secrets] :
      schema.catalog_name == "adb_ixian_forge"
    ])
    error_message = "The observability, mcps, skills, models and agent_secrets schemas must live in adb_ixian_forge, the catalog created with the workspace."
  }
}

run "unified_tracing_has_its_schema" {
  command = plan

  module {
    source = "./modules/schemas"
  }

  # Unified tracing is pointed at this schema by hand, and Databricks creates
  # unity_gateway_otel_spans in it (infra/README.md).
  assert {
    condition     = databricks_schema.observability.name == "observability"
    error_message = "Unified tracing writes to adb_ixian_forge.observability."
  }
}

run "mcp_services_and_skills_have_their_schemas" {
  command = plan

  module {
    source = "./modules/schemas"
  }

  assert {
    condition     = databricks_schema.mcps.name == "mcps"
    error_message = "The Operator's own MCP services go in adb_ixian_forge.mcps."
  }

  assert {
    condition     = databricks_schema.skills.name == "skills"
    error_message = "Unity Catalog skills go in adb_ixian_forge.skills."
  }
}

run "external_models_have_their_schema" {
  command = plan

  module {
    source = "./modules/schemas"
  }

  # Model provider services and the model services on top of them (ADR-0007).
  assert {
    condition     = databricks_schema.models.name == "models"
    error_message = "Model provider services and model services go in adb_ixian_forge.models."
  }
}

run "secrets_for_cloud_agents_have_their_own_schema" {
  command = plan

  module {
    source = "./modules/schemas"
  }

  assert {
    condition     = databricks_schema.agent_secrets.name == "agent_secrets"
    error_message = "Secrets Cloud Agents may read go in adb_ixian_forge.agent_secrets, apart from every other secret."
  }
}

# Destroying a schema with force_destroy drops everything in it, the trace
# table included. Terraform must refuse instead.
run "no_schema_can_be_destroyed_with_its_contents" {
  command = plan

  module {
    source = "./modules/schemas"
  }

  assert {
    condition = alltrue([
      for schema in [databricks_schema.observability, databricks_schema.mcps, databricks_schema.skills, databricks_schema.models, databricks_schema.agent_secrets] :
      schema.force_destroy != true
    ])
    error_message = "No schema may set force_destroy: it would drop the trace table, MCP services, skills, model services or secrets with it."
  }
}
