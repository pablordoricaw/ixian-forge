# The workspace root: workspace-level configuration of adb-ixian-forge, applied
# by the Operator, who is workspace admin.
#
# The workspace URL comes from the adb-ixian-forge profile in ~/.databrickscfg
# (infra/README.md), which signs the Operator in with Databricks OAuth through
# Entra ID. Nothing about the workspace is committed, and the provider never
# needs the personal access tokens this root turns off.
provider "databricks" {
  profile = "adb-ixian-forge"
}

module "settings" {
  source = "./modules/settings"
}

module "previews" {
  source = "./modules/previews"
}

module "schemas" {
  source = "./modules/schemas"
}
