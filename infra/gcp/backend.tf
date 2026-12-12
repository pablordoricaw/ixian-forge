# Backend config is committed (ADR-0003). State is in the Azure state account
# like every other root, reached as the Operator through `az login`.
terraform {
  backend "azurerm" {
    resource_group_name  = "rg-ixian-forge-tfstate"
    storage_account_name = "stixianforgetfstate"
    container_name       = "tfstate"
    key                  = "gcp.tfstate"
    use_azuread_auth     = true
  }
}
