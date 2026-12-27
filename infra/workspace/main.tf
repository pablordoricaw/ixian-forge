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

# Only to find the Foundry access connector the platform root created. The
# subscription comes from ARM_SUBSCRIPTION_ID (the mise tasks set it from
# `az account show`), so no subscription id is committed.
provider "azurerm" {
  features {}
}

data "azurerm_databricks_access_connector" "foundry" {
  name                = "ac-ixian-forge-foundry"
  resource_group_name = "rg-ixian-forge-eastus2"
}

# The Operator, who applies this root.
data "databricks_current_user" "operator" {}

module "settings" {
  source = "./modules/settings"
}

module "previews" {
  source = "./modules/previews"
}

module "schemas" {
  source = "./modules/schemas"
}

module "warehouse" {
  source = "./modules/warehouse"
}

module "foundry" {
  source = "./modules/foundry"

  access_connector_id = data.azurerm_databricks_access_connector.foundry.id
  schema              = module.schemas.models
  operator            = data.databricks_current_user.operator.user_name
}

module "anthropic" {
  source = "./modules/anthropic"

  schema   = module.schemas.models
  operator = data.databricks_current_user.operator.user_name
}

module "gemini" {
  source = "./modules/gemini"

  schema            = module.schemas.models
  gemini_project_id = var.gemini_project_id
  operator          = data.databricks_current_user.operator.user_name
}

module "cloud_agents" {
  source = "./modules/cloud_agents"

  models_schema        = module.schemas.models
  model_services       = module.foundry.model_services
  agent_secrets_schema = module.schemas.agent_secrets
}
