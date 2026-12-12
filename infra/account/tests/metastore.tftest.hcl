# Plan-time checks of the metastore module against a mock provider. terraform
# test keeps its own in-memory state, so these never touch the Databricks
# account. tests/test_metastore_guard.py checks the metastore's prevent_destroy,
# which terraform test can't see.

mock_provider "databricks" {
  mock_data "databricks_user" {
    defaults = {
      id = "2222222222222222"
    }
  }
}

variables {
  operator_email = "operator@example.com"
  metastore_name = "metastore_azure_eastus2"
  region         = "eastus2"
}

run "metastore_admins_is_an_account_group" {
  command = plan

  module {
    source = "./modules/metastore"
  }

  assert {
    condition     = databricks_group.metastore_admins.display_name == "metastore-admins"
    error_message = "The metastore admins group is the account group metastore-admins."
  }
}

run "the_operator_is_a_metastore_admin_through_the_group" {
  command = plan

  module {
    source = "./modules/metastore"
  }

  assert {
    condition     = data.databricks_user.operator.user_name == "operator@example.com"
    error_message = "The group member must be the Operator, looked up by the address az signed in as."
  }

  assert {
    condition     = databricks_group_member.operator.member_id == "2222222222222222"
    error_message = "The Operator must be a member of metastore-admins."
  }
}

run "the_group_owns_the_metastore" {
  command = plan

  module {
    source = "./modules/metastore"
  }

  assert {
    condition     = databricks_metastore.this.owner == "metastore-admins"
    error_message = "metastore-admins must own the metastore, so its members are metastore admins."
  }

  # Changing either forces a new metastore; they must match the one imported.
  assert {
    condition     = databricks_metastore.this.name == "metastore_azure_eastus2" && databricks_metastore.this.region == "eastus2"
    error_message = "The metastore must be declared with the imported metastore's name and region."
  }
}

# The provider defaults the recipient token lifetime to a year, but the
# imported metastore reports 0. Declaring 0 keeps the import from changing
# Delta Sharing: only the owner changes.
run "the_import_leaves_delta_sharing_as_it_is" {
  command = plan

  module {
    source = "./modules/metastore"
  }

  assert {
    condition     = databricks_metastore.this.delta_sharing_recipient_token_lifetime_in_seconds == 0
    error_message = "The metastore must keep the recipient token lifetime it reports (0), not the provider's default."
  }

  assert {
    condition     = databricks_metastore.this.delta_sharing_scope == "INTERNAL"
    error_message = "The metastore must keep the Delta Sharing scope it reports (INTERNAL)."
  }
}
