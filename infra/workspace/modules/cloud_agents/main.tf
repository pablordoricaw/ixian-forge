# What Cloud Agents may use in Unity Catalog (issue #10): the three Foundry
# models through the Unity Gateway, and the secrets in agent_secrets. They run
# as sp-cloud-agents with only the grants they need (ADR-0002), so anything not
# granted here is meant to be refused: the Gemini and Claude services, the model
# provider services, and every other secret.
#
# Every grant is a databricks_grant, which owns one principal's privileges on
# one object. databricks_grants owns the whole object and would remove the
# Operator's grants.

# The account root creates the principal. Looked up by name, so no ID is
# committed; the lookup fails unless exactly one principal has it. In a grant, a
# service principal goes by its application ID.
data "databricks_service_principal" "cloud_agents" {
  display_name = "sp-cloud-agents"
}

# Explicit, because Unity Gateway ignores the USE CATALOG that the
# workspace-local users group holds (see the foundry module).
resource "databricks_grant" "catalog_use" {
  catalog    = split(".", var.models_schema)[0]
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["USE_CATALOG"]
}

# USE_SCHEMA only: the Gemini key is a secret in this schema, so READ_SECRET
# here would expose it.
resource "databricks_grant" "models_use" {
  schema     = var.models_schema
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["USE_SCHEMA"]
}

resource "databricks_grant" "model_service_execute" {
  for_each = var.model_services

  model_service = each.value
  principal     = data.databricks_service_principal.cloud_agents.application_id
  privileges    = ["EXECUTE"]
}

# Covers every secret in the schema, including ones added later.
resource "databricks_grant" "agent_secrets_read" {
  schema     = var.agent_secrets_schema
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["USE_SCHEMA", "READ_SECRET"]
}
