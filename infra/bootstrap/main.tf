# The subscription comes from ARM_SUBSCRIPTION_ID (the mise tasks set it from
# `az account show`), so no subscription id is committed.
provider "azurerm" {
  features {
    # Everything here goes through the management plane (the container via
    # storage_account_id). With shared keys off, data plane calls would need a
    # data role the same apply is still creating, so the provider makes none.
    storage {
      data_plane_available = false
    }
  }
}

locals {
  tags = {
    project    = "ixian-forge"
    managed-by = "terraform"
    repo       = "ixian-forge"
  }
}

# Kept apart from the platform's resource groups, so tearing the platform
# down can never take Terraform state with it.
resource "azurerm_resource_group" "tfstate" {
  name     = "rg-ixian-forge-tfstate"
  location = var.location
  tags     = local.tags

  lifecycle {
    prevent_destroy = true
  }
}

# The name is committed in every root's backend block (ADR-0003), so the
# account must not be reachable by name alone: no shared keys, no anonymous
# blobs, Entra ID with an RBAC data role only.
resource "azurerm_storage_account" "tfstate" {
  name                = "stixianforgetfstate"
  resource_group_name = azurerm_resource_group.tfstate.name
  location            = azurerm_resource_group.tfstate.location

  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS"

  shared_access_key_enabled        = false
  allow_nested_items_to_be_public  = false
  default_to_oauth_authentication  = true
  min_tls_version                  = "TLS1_2"
  https_traffic_only_enabled       = true
  cross_tenant_replication_enabled = false

  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = 30
    }

    container_delete_retention_policy {
      days = 30
    }
  }

  tags = local.tags

  lifecycle {
    prevent_destroy = true
  }
}

# Created through the management plane (storage_account_id), which works
# with shared keys off and before the Operator's data role exists.
resource "azurerm_storage_container" "tfstate" {
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.tfstate.id
  container_access_type = "private"

  lifecycle {
    prevent_destroy = true
  }
}

data "azurerm_client_config" "current" {}

# The Operator runs Terraform after `az login`; this is their only way into
# state, since the account accepts no keys.
resource "azurerm_role_assignment" "operator_state_data" {
  scope                = azurerm_storage_account.tfstate.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}
