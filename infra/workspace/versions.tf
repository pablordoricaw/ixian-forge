terraform {
  required_version = "~> 1.17"

  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.146"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}
