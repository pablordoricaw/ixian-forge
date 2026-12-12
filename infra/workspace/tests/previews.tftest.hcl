# Plan-time checks of the workspace previews module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "databricks" {}

run "omnigent_preview_is_on" {
  command = plan

  module {
    source = "./modules/previews"
  }

  # The key comes from the settings metadata endpoint
  # (GET /api/2.1/settings-metadata), where its display_name is "Omnigent".
  assert {
    condition     = databricks_workspace_setting_v2.omnigent.name == "omnigents"
    error_message = "The Omnigent preview's settings v2 key is omnigents."
  }

  assert {
    condition     = databricks_workspace_setting_v2.omnigent.boolean_val.value == true
    error_message = "The Omnigent preview must be on."
  }
}

run "unity_gateway_managed_configuration_preview_is_on" {
  command = plan

  module {
    source = "./modules/previews"
  }

  # display_name "Unity Gateway Managed Configuration" in the settings metadata.
  # The coding agent configuration can only be published with it on.
  assert {
    condition     = databricks_workspace_setting_v2.unity_gateway_managed_config.name == "unity_gateway_managed_config"
    error_message = "The Unity Gateway Managed Configuration preview's settings v2 key is unity_gateway_managed_config."
  }

  assert {
    condition     = databricks_workspace_setting_v2.unity_gateway_managed_config.boolean_val.value == true
    error_message = "The Unity Gateway Managed Configuration preview must be on."
  }
}
