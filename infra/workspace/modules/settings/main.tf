# Workspace settings, through the settings v2 API. Find a setting's key with the
# settings metadata endpoint, which is paged (follow next_page_token):
#   databricks api get "/api/2.1/settings-metadata?page_size=200" -p adb-ixian-forge

# Personal access tokens ("Personal access tokens" in settings metadata) are
# off, so the only ways in are Entra OAuth (the Operator, ug, omni) and OAuth
# for service principals.
resource "databricks_workspace_setting_v2" "personal_access_tokens" {
  name = "enableTokensConfig"

  boolean_val = {
    value = false
  }
}

# Legacy access ("Disable legacy access" in settings metadata) is disabled: no
# direct Hive metastore access, no fallback mode on external locations, no
# Databricks Runtime before 13.3 LTS. A serverless workspace already reports it
# disabled; declaring it keeps it that way. The API refuses it while the default
# catalog is hive_metastore or spark_catalog, and here it is adb_ixian_forge.
resource "databricks_workspace_setting_v2" "disable_legacy_access" {
  name = "disable_legacy_access"

  boolean_val = {
    value = true
  }
}
