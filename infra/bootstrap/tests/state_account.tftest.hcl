# Plan-time checks of the bootstrap root against a mock azurerm provider.
# terraform test keeps its own in-memory state, so these never touch the
# remote backend or Azure.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      object_id = "00000000-0000-0000-0000-00000000a11c"
    }
  }
}

run "state_resource_group_is_named_and_tagged" {
  command = plan

  assert {
    condition     = azurerm_resource_group.tfstate.name == "rg-ixian-forge-tfstate"
    error_message = "State resource group must be rg-ixian-forge-tfstate."
  }

  assert {
    condition = azurerm_resource_group.tfstate.tags == tomap({
      project    = "ixian-forge"
      managed-by = "terraform"
      repo       = "ixian-forge"
    })
    error_message = "State resource group must carry the project tags."
  }
}

run "state_account_only_admits_entra_identities" {
  command = plan

  assert {
    condition     = azurerm_storage_account.tfstate.name == "stixianforgetfstate"
    error_message = "State account name must match the committed backend blocks."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.resource_group_name == "rg-ixian-forge-tfstate"
    error_message = "State account must live in the state resource group."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.shared_access_key_enabled == false
    error_message = "Shared-key access must be disabled."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.allow_nested_items_to_be_public == false
    error_message = "Anonymous blob access must be disabled."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.default_to_oauth_authentication == true
    error_message = "The portal must default to Entra ID auth."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.min_tls_version == "TLS1_2"
    error_message = "State account must require TLS 1.2."
  }

  assert {
    condition = azurerm_storage_account.tfstate.tags == tomap({
      project    = "ixian-forge"
      managed-by = "terraform"
      repo       = "ixian-forge"
    })
    error_message = "State account must carry the project tags."
  }
}

run "state_container_is_private_and_recoverable" {
  command = plan

  assert {
    condition     = azurerm_storage_container.tfstate.name == "tfstate"
    error_message = "State container must be tfstate, as the backend blocks expect."
  }

  assert {
    condition     = azurerm_storage_container.tfstate.container_access_type == "private"
    error_message = "State container must be private."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.blob_properties[0].versioning_enabled == true
    error_message = "Blob versioning must be on, so an overwritten state can be restored."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.blob_properties[0].delete_retention_policy[0].days >= 7
    error_message = "Deleted state blobs must be kept for at least 7 days."
  }

  assert {
    condition     = azurerm_storage_account.tfstate.blob_properties[0].container_delete_retention_policy[0].days >= 7
    error_message = "A deleted state container must be kept for at least 7 days."
  }
}

run "operator_reaches_state_through_an_rbac_data_role" {
  command = plan

  override_resource {
    target          = azurerm_storage_account.tfstate
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-tfstate/providers/Microsoft.Storage/storageAccounts/stixianforgetfstate"
    }
  }

  assert {
    condition     = azurerm_role_assignment.operator_state_data.role_definition_name == "Storage Blob Data Contributor"
    error_message = "The Operator must hold Storage Blob Data Contributor on the state account."
  }

  assert {
    condition     = azurerm_role_assignment.operator_state_data.principal_id == "00000000-0000-0000-0000-00000000a11c"
    error_message = "The data role must go to the identity running Terraform (the Operator)."
  }

  assert {
    condition     = azurerm_role_assignment.operator_state_data.scope == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-tfstate/providers/Microsoft.Storage/storageAccounts/stixianforgetfstate"
    error_message = "The data role must be scoped to the state account, not wider."
  }
}
