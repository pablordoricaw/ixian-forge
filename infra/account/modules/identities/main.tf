# sp-cloud-agents: the identity Cloud Agents run as, never the Operator
# (ADR-0002). With no application_id, Databricks creates and manages the
# principal, so there is no Entra app registration behind it. It gets no admin
# role and is a plain user of the workspace. Its OAuth secret is not created
# here, so no credential ever lands in Terraform state.
resource "databricks_service_principal" "cloud_agents" {
  display_name = "sp-cloud-agents"
}

resource "databricks_mws_permission_assignment" "cloud_agents" {
  workspace_id = var.workspace_id
  principal_id = databricks_service_principal.cloud_agents.id
  permissions  = ["USER"]
}
