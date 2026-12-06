# Plan-time checks of the account previews module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# Databricks account.

mock_provider "databricks" {}

run "enhanced_unity_gateway_preview_is_on" {
  command = plan

  module {
    source = "./modules/previews"
  }

  # The key comes from the settings metadata endpoint
  # (GET /api/2.1/accounts/{account_id}/settings-metadata), where its
  # display_name is "Enhanced Unity AI Gateway".
  assert {
    condition     = databricks_account_setting_v2.enhanced_unity_gateway.name == "ai_gateway_v2_preview"
    error_message = "The Enhanced Unity Gateway preview's settings v2 key is ai_gateway_v2_preview."
  }

  assert {
    condition     = databricks_account_setting_v2.enhanced_unity_gateway.boolean_val.value == true
    error_message = "The Enhanced Unity Gateway preview must be on."
  }
}
