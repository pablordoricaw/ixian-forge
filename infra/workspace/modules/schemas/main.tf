# Schemas in adb_ixian_forge, the catalog created with the workspace. Its owner
# is the workspace admins group, so the Operator can create them. They inherit
# the catalog's managed storage, which Unity Catalog skills need.

# Unified tracing writes the unity_gateway_otel_spans table here. The table
# isn't declared: a metastore admin points tracing at this schema by hand in
# Unity Gateway > Govern > Traces, and Databricks creates it (infra/README.md).
resource "databricks_schema" "observability" {
  catalog_name = "adb_ixian_forge"
  name         = "observability"
  comment      = "Unified tracing: Unity Gateway creates unity_gateway_otel_spans here."
}

# The Operator's own MCP services. Empty for now: the coding agent
# configuration adds adb_ixian_forge.mcps.* once it holds a service, because
# publishing refuses a schema with no MCP services.
resource "databricks_schema" "mcps" {
  catalog_name = "adb_ixian_forge"
  name         = "mcps"
  comment      = "Unity Gateway MCP services for the Coding Agents."
}

# Unity Catalog skills. Empty for now: issue #13 publishes the Databricks agent
# skills here.
resource "databricks_schema" "skills" {
  catalog_name = "adb_ixian_forge"
  name         = "skills"
  comment      = "Unity Catalog skills for the Coding Agents."
}

# Unity Gateway model provider services for external model providers, and the
# model services on top of them that Smart Routing can pick (ADR-0007). The
# foundry module creates them.
resource "databricks_schema" "models" {
  catalog_name = "adb_ixian_forge"
  name         = "models"
  comment      = "Unity Gateway model provider services and model services for external models."
}

# Secrets for Cloud Agents, such as their GitHub credential (issue #10), and no
# others. sp-cloud-agents gets READ SECRET on each secret, not on the schema (see
# the cloud_agents module). The Operator stores the values, as infra/README.md
# says: Terraform would keep them in state.
resource "databricks_schema" "agent_secrets" {
  catalog_name = "adb_ixian_forge"
  name         = "agent_secrets"
  comment      = "Secrets for Cloud Agents. sp-cloud-agents can read a secret only once READ SECRET is granted on it."
}
