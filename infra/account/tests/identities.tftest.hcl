# Plan-time checks of the account identities module against a mock provider.

mock_provider "databricks" {
  mock_resource "databricks_service_principal" {
    defaults = {
      id = "1234567890123456"
    }
  }
}

run "cloud_agents_principal_is_databricks_managed_and_a_workspace_user" {
  command = apply

  module {
    source = "./modules/identities"
  }

  variables {
    workspace_id = 7405611198792691
  }

  assert {
    condition     = databricks_service_principal.cloud_agents.display_name == "sp-cloud-agents"
    error_message = "The Cloud Agent service principal must be named sp-cloud-agents."
  }

  # No application_id in config means Databricks creates and manages the
  # principal: there is no Entra app registration behind it.
  assert {
    condition     = databricks_service_principal.cloud_agents.external_id == null
    error_message = "sp-cloud-agents must be Databricks-managed, not synced from Entra ID."
  }

  assert {
    condition     = databricks_mws_permission_assignment.cloud_agents.workspace_id == 7405611198792691
    error_message = "sp-cloud-agents must be assigned to the given workspace."
  }

  assert {
    condition     = databricks_mws_permission_assignment.cloud_agents.principal_id == 1234567890123456
    error_message = "The workspace assignment must be for sp-cloud-agents."
  }

  assert {
    condition     = databricks_mws_permission_assignment.cloud_agents.permissions == toset(["USER"])
    error_message = "sp-cloud-agents must be a plain workspace user, never ADMIN (ADR-0002)."
  }

  assert {
    condition     = output.cloud_agents_application_id == databricks_service_principal.cloud_agents.application_id
    error_message = "The module must expose the principal's application ID, which Cloud Agents authenticate as."
  }
}
