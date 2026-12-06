# The egress decision in code (ADR-0002). The workspace stays at FULL_ACCESS so
# Sandboxes can be used, but through a named policy bound to it rather than the
# account's default-policy, so turning on serverless egress control shows up as
# drift.
resource "databricks_account_network_policy" "full_access" {
  network_policy_id = "np-full-access"

  egress = {
    network_access = {
      restriction_mode = "FULL_ACCESS"

      # What the API reports for a FULL_ACCESS policy; declared so a second
      # plan shows no changes.
      policy_enforcement = {
        enforcement_mode = "ENFORCED"
      }
    }
  }
}

resource "databricks_workspace_network_option" "workspace" {
  workspace_id      = var.workspace_id
  network_policy_id = databricks_account_network_policy.full_access.network_policy_id
}
