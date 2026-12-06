# Workspace previews, through the settings v2 API. Find a preview's key with the
# settings metadata endpoint:
#   databricks api get /api/2.1/settings-metadata -p adb-ixian-forge
#
# The Databricks Sandbox preview belongs here too, but isn't declared yet: the
# metadata doesn't list it, and its key, lakebox, is refused with "being rolled
# out in phases and is not yet available for current workspace". Declaring it
# would fail every apply until Databricks rolls it out to the workspace.

# Omnigent ("Omnigent" in settings metadata): the meta-harness, served at
# <workspace>/omnigent.
resource "databricks_workspace_setting_v2" "omnigent" {
  name = "omnigents"

  boolean_val = {
    value = true
  }
}
