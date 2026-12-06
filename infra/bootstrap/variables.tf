variable "location" {
  description = "Azure region for the state resource group and storage account. Matches rg-ixian-forge, where the Databricks workspace goes."
  type        = string
  default     = "eastus2"
}
