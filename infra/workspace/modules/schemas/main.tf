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

# Secrets Cloud Agents may read, such as their GitHub credential (issue #10).
# sp-cloud-agents holds READ SECRET on the whole schema, so nothing else belongs
# here. The Operator stores the values by hand: Terraform would keep them in
# state.
resource "databricks_schema" "agent_secrets" {
  catalog_name = "adb_ixian_forge"
  name         = "agent_secrets"
  comment      = "Secrets Cloud Agents may read. sp-cloud-agents can read every secret in this schema."
}
