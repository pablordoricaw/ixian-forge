# Bootstrap's state lives in the account it creates (ADR-0003). Its first run
# swaps this for local state through a gitignored backend_override.tf, then
# `mise run bootstrap:migrate` moves the state in here.
terraform {
  backend "azurerm" {
    resource_group_name  = "rg-ixian-forge-tfstate"
    storage_account_name = "stixianforgetfstate"
    container_name       = "tfstate"
    key                  = "bootstrap.tfstate"
    use_azuread_auth     = true
  }
}
