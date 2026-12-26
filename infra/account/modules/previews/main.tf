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

# Smart Routing ("Smart Routing" in settings metadata): routing across models
# and Coding Agents, for the whole account.
resource "databricks_account_setting_v2" "smart_routing" {
  name = "smart_routing"

  boolean_val = {
    value = true
  }
}

# TypeSafe AI Models ("TypeSafe AI Models" in settings metadata, Beta). Smart
# Routing picks a subagent's model by calling system.ai.openjev-qwen35-4b over
# the typesafe/v1/systemone API, so it looks like it needs this. It isn't
# enough alone: over a day after this was turned on, that model still returned a 403
# "Access to this model is disabled for your workspace" (#16).
# Turning it on accepts TypeSafe AI, Inc.'s own terms and privacy policy for
# what is sent to its models, which includes subagent task descriptions.
resource "databricks_account_setting_v2" "typesafe_ai_models" {
  name = "enable_typesafe_ai_models"

  boolean_val = {
    value = true
  }
}
