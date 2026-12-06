# Plan-time checks of the account root's wiring against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# Databricks account.

mock_provider "databricks" {}

variables {
  operator_email = "operator@example.com"
}

override_data {
  target = data.databricks_mws_workspaces.all
  values = {
    ids = {
      "adb-other"       = 1111111111111111
      "adb-ixian-forge" = 7405611198792691
    }
  }
}

run "the_root_configures_the_adb_ixian_forge_workspace" {
  command = plan

  assert {
    condition     = output.workspace_id == 7405611198792691
    error_message = "The account root must configure adb-ixian-forge, found by name in the account."
  }
}

run "a_missing_workspace_fails_the_plan" {
  command = plan

  override_data {
    target = data.databricks_mws_workspaces.all
    values = {
      ids = {
        "adb-other" = 1111111111111111
      }
    }
  }

  expect_failures = [data.databricks_mws_workspaces.all]
}
