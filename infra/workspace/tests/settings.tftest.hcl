# Plan-time checks of the workspace settings module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "databricks" {}

run "personal_access_tokens_are_off" {
  command = plan

  module {
    source = "./modules/settings"
  }

  # display_name "Personal access tokens" in the settings metadata.
  assert {
    condition     = databricks_workspace_setting_v2.personal_access_tokens.name == "enableTokensConfig"
    error_message = "The personal access tokens setting's settings v2 key is enableTokensConfig."
  }

  assert {
    condition     = databricks_workspace_setting_v2.personal_access_tokens.boolean_val.value == false
    error_message = "Personal access tokens must be off: the only ways in are Entra OAuth and OAuth for service principals."
  }
}

run "legacy_access_is_disabled" {
  command = plan

  module {
    source = "./modules/settings"
  }

  # display_name "Disable legacy access" in the settings metadata.
  assert {
    condition     = databricks_workspace_setting_v2.disable_legacy_access.name == "disable_legacy_access"
    error_message = "The legacy access setting's settings v2 key is disable_legacy_access."
  }

  assert {
    condition     = databricks_workspace_setting_v2.disable_legacy_access.boolean_val.value == true
    error_message = "Legacy access must be disabled."
  }
}
