# Workspace previews, through the settings v2 API. Find a preview's key with the
# settings metadata endpoint, which is paged (follow next_page_token):
#   databricks api get "/api/2.1/settings-metadata?page_size=200" -p adb-ixian-forge
#
# The Databricks Sandbox preview (lakebox) isn't declared yet: it hasn't rolled
# out to the workspace. See "The Databricks Sandbox preview" in infra/README.md
# and issue #12.

# Omnigent ("Omnigent" in settings metadata): the meta-harness, served at
# <workspace>/omnigent.
resource "databricks_workspace_setting_v2" "omnigent" {
  name = "omnigents"

  boolean_val = {
    value = true
  }
}

# Unity Gateway Managed Configuration ("Unity Gateway Managed Configuration" in
# settings metadata, Beta): lets a workspace admin publish the coding agent
# configuration that ug applies on each Local Host (agents/README.md).
resource "databricks_workspace_setting_v2" "unity_gateway_managed_config" {
  name = "unity_gateway_managed_config"

  boolean_val = {
    value = true
  }
}
