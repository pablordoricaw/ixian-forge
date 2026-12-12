# The account root: account-level configuration of the Databricks account,
# applied by the Operator, who is account admin (ADR-0005).
#
# The Operator authenticates through the Azure CLI. The account ID and the Entra
# tenant come from the adb-pablordoricaw-account profile in ~/.databrickscfg
# (infra/README.md), so neither is committed. The tenant must be pinned
# (azure_tenant_id there, or ARM_TENANT_ID): without it the token is requested
# from the `common` tenant, and the Operator's personal account is refused.
provider "databricks" {
  host      = "https://accounts.azuredatabricks.net"
  profile   = "adb-pablordoricaw-account"
  auth_type = "azure-cli"
}

# The platform root creates the workspace through ARM, which doesn't know its
# Databricks workspace ID. Look it up by name in the account instead of
# reading the platform root's state.
data "databricks_mws_workspaces" "all" {
  lifecycle {
    postcondition {
      condition     = contains(keys(self.ids), local.workspace_name)
      error_message = "The Databricks account has no ${local.workspace_name} workspace. Apply the platform root first."
    }
  }
}

locals {
  workspace_name = "adb-ixian-forge"
  workspace_id   = data.databricks_mws_workspaces.all.ids[local.workspace_name]
}

module "network_policy" {
  source       = "./modules/network_policy"
  workspace_id = local.workspace_id
}

module "previews" {
  source = "./modules/previews"
}

module "identities" {
  source       = "./modules/identities"
  workspace_id = local.workspace_id
}

module "budget" {
  source         = "./modules/budget"
  operator_email = var.operator_email
}

# The metastore Databricks created for eastus2 with the workspace. It's looked
# up by name, so its ID isn't committed, and imported so the metastore module
# can make metastore-admins its owner (ADR-0006). Once imported, the import
# block is a no-op.
locals {
  metastore_name   = "metastore_azure_eastus2"
  metastore_region = "eastus2"
}

data "databricks_metastore" "this" {
  name = local.metastore_name
}

import {
  to = module.metastore.databricks_metastore.this
  id = data.databricks_metastore.this.metastore_id
}

module "metastore" {
  source         = "./modules/metastore"
  operator_email = var.operator_email
  metastore_name = local.metastore_name
  region         = local.metastore_region
}
