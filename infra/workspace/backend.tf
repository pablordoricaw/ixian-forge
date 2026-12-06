# Backend config is committed (ADR-0003).
terraform {
  backend "azurerm" {
    resource_group_name  = "rg-ixian-forge-tfstate"
    storage_account_name = "stixianforgetfstate"
    container_name       = "tfstate"
    key                  = "workspace.tfstate"
    use_azuread_auth     = true
  }
}
