# Account previews, through the settings v2 API. Find a preview's key with the
# settings metadata endpoint:
#   databricks api get /api/2.1/accounts/<account id>/settings-metadata -p adb-pablordoricaw-account

# Enhanced Unity Gateway ("Enhanced Unity AI Gateway" in settings metadata):
# the Unity Gateway's beta features (service policies, unified tracing, agent
# services).
resource "databricks_account_setting_v2" "enhanced_unity_gateway" {
  name = "ai_gateway_v2_preview"

  boolean_val = {
    value = true
  }
}
