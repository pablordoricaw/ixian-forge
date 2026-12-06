variable "location" {
  description = "Azure region for the state resource group and storage account. Matches rg-ixian-forge-eastus2, where the Databricks workspace goes."
  type        = string
  default     = "eastus2"
}
