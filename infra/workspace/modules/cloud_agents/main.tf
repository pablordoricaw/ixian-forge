# What Cloud Agents may use in the workspace (issue #10): the three Foundry
# models through the Unity Gateway, and secrets in agent_secrets that are granted
# one by one. They run as sp-cloud-agents with only the grants they need
# (ADR-0002), so anything not granted here is meant to be refused: the Gemini and
# Claude services, the model provider services, and every other secret.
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

# Workspace access, the least entitlement Omnigent accepts: its API refuses a
# principal with only consumer access (2026-12-27). Being assigned to the
# workspace gives none. It also allows creating notebooks, jobs, models and
# pipelines, which can start serverless compute that the Unity Gateway budget
# doesn't cover.
#
# This resource owns every entitlement of the principal in this workspace. The
# account root creates the principal and assigns it here, but sets none.
resource "databricks_entitlements" "cloud_agents" {
  service_principal_id = data.databricks_service_principal.cloud_agents.sp_id
  workspace_access     = true
}

# Explicit, because Unity Gateway ignores the USE CATALOG that the
# workspace-local users group holds (see the foundry module).
resource "databricks_grant" "catalog_use" {
  catalog    = split(".", var.models_schema)[0]
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["USE_CATALOG"]
}

# USE_SCHEMA only. The Gemini key is a secret in this schema, and must stay
# unreadable to Cloud Agents.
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

# Reading a secret also needs READ_SECRET, which has to go on each secret:
# Databricks refused it on this schema with "Privilege READ SECRET is not
# applicable to this entity" (2026-12-27), though its docs allow that.
resource "databricks_grant" "agent_secrets_use" {
  schema     = var.agent_secrets_schema
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["USE_SCHEMA"]
}

# The agents' GitHub token. The Operator stores it with
# `mise run agents:sandbox:github-token`, because Terraform would keep the value
# in state. It must exist before the apply: a grant on a missing secret fails.
# Renewing the token updates the secret in place, so this grant stays.
resource "databricks_grant" "github_credential_read" {
  secret     = "${var.agent_secrets_schema}.github_credential"
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["READ_SECRET"]
}
