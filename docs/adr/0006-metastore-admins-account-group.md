---
status: accepted
---

# The metastore-admins account group owns the metastore

Databricks created the `eastus2` metastore automatically with the workspace, and made its owner an identity (`e1e7736c-…`) that is no user, group or service principal of the Databricks account, nor any Entra ID object. No one could act as metastore admin, so no one could set up Unified Tracing, which needs one. So the account root creates the Databricks account group `metastore-admins`, adds the Operator to it, and makes it the metastore's owner. To do that it imports the metastore into its state and declares it as `databricks_metastore` with `prevent_destroy`.

## Considered Options

- **The Operator's user as owner**: rejected. It ties the metastore's most powerful role to one personal identity, and changing who holds it means changing the owner again.
- **An Entra ID group**: rejected. It would reach the Databricks account only through identity sync from Entra ID, which isn't set up and isn't worth setting up for one member.
- **A one-off `databricks account metastores update` call**: rejected. It avoids importing the metastore, but the owner wouldn't be recorded in code, and every other account-level setting is.

## Consequences

- Who is metastore admin is decided by membership of `metastore-admins`, in `infra/account/modules/metastore`. The Operator is the only member, looked up by the `az` address `account:plan` passes as `TF_VAR_operator_email`.
- Terraform now manages the whole metastore, so a destroy, or a replacement forced by a changed `name` or `region`, would delete every catalog in it. `prevent_destroy` makes Terraform refuse any such plan, and `tests/test_metastore_guard.py` fails if it is removed. It also checks `force_destroy` is never set.
- `prevent_destroy` lives in the resource's config, so it guards only while that config exists. Deleting or renaming the `metastore` module call would plan a destroy with no guard left, so the same test checks that `infra/account` still calls the module and imports the metastore. To stop managing the metastore, never delete the config: replace it with `removed { from = module.metastore.databricks_metastore.this; lifecycle { destroy = false } }`, which drops it from state and leaves it in place. A rename needs a `moved` block.
- Only the owner is meant to change. Delta Sharing's scope and recipient token lifetime are declared as the metastore reported them (`INTERNAL`, 0), because the provider would otherwise apply its one-year lifetime default. Any other attribute that shows up in a plan is drift to look at, not to apply.
- The metastore is looked up by name, so its ID isn't committed. The `import` block stays in `infra/account/main.tf` and does nothing once the metastore is in state.
- Account admins can always reassign the owner, so the break-glass user (ADR-0005) can recover metastore admin without being in the group.
