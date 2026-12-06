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
