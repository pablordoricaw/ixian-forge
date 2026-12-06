# Plan-time checks of the network policy module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# Databricks account.

mock_provider "databricks" {}

run "the_workspace_is_bound_to_a_named_full_access_policy" {
  command = plan

  module {
    source = "./modules/network_policy"
  }

  variables {
    workspace_id = 7405611198792691
  }

  assert {
    condition     = databricks_account_network_policy.full_access.network_policy_id == "np-full-access"
    error_message = "The policy must be the named np-full-access policy, not the account default (ADR-0002)."
  }

  assert {
    condition     = databricks_account_network_policy.full_access.egress.network_access.restriction_mode == "FULL_ACCESS"
    error_message = "Serverless egress must stay FULL_ACCESS, so Sandboxes can be used (ADR-0002)."
  }

  # The API reports ENFORCED for a FULL_ACCESS policy; declaring it keeps a
  # second plan clean.
  assert {
    condition     = databricks_account_network_policy.full_access.egress.network_access.policy_enforcement.enforcement_mode == "ENFORCED"
    error_message = "The policy must be enforced, not dry run."
  }

  assert {
    condition     = databricks_workspace_network_option.workspace.workspace_id == 7405611198792691
    error_message = "The binding must target the given workspace."
  }

  assert {
    condition     = databricks_workspace_network_option.workspace.network_policy_id == "np-full-access"
    error_message = "The workspace must be bound to np-full-access."
  }
}
