# The metastore admins: an account group, so membership, not the metastore's
# owner, decides who is one (ADR-0006). It is a Databricks account group, not
# an Entra ID group, so no identity sync is needed. The Operator is its only
# member. Account admins can always reassign the owner, which is how the
# break-glass user (ADR-0005) recovers it.
resource "databricks_group" "metastore_admins" {
  display_name = "metastore-admins"
}

data "databricks_user" "operator" {
  user_name = var.operator_email
}

resource "databricks_group_member" "operator" {
  group_id  = databricks_group.metastore_admins.id
  member_id = data.databricks_user.operator.id
}

# The metastore Databricks created with the workspace, owned until now by an
# identity no one can act as. The root imports it only to make metastore-admins
# its owner. Destroying it would delete every catalog in it, so Terraform must
# never do that: prevent_destroy stops any plan that would, including one that
# replaces it because name or region changed (tests/test_metastore_guard.py).
# Every other attribute is left to the provider to read.
resource "databricks_metastore" "this" {
  name   = var.metastore_name
  region = var.region
  owner  = databricks_group.metastore_admins.display_name

  # Delta Sharing as the metastore reports it. The provider requires both
  # together, and left out, its one-year token lifetime default would change
  # Delta Sharing as a side effect of the import.
  delta_sharing_scope                               = "INTERNAL"
  delta_sharing_recipient_token_lifetime_in_seconds = 0

  # Hand ownership over only once the Operator is in the group, so there is no
  # moment when the new owner has no member.
  depends_on = [databricks_group_member.operator]

  lifecycle {
    prevent_destroy = true
  }
}
