# Terraform roots

| Root | State key | What it holds |
| --- | --- | --- |
| [bootstrap](bootstrap/) | `bootstrap.tfstate` | `rg-ixian-forge-tfstate` and the `stixianforgetfstate` state account |
| [platform](platform/) | `platform.tfstate` | `rg-ixian-forge-eastus2` and the serverless-only `adb-ixian-forge` workspace |

State lives in the `tfstate` container of `stixianforgetfstate`, in its own resource group, so tearing the platform down can never delete state. Each root's committed `backend "azurerm"` block names the full backend (ADR-0003). The account accepts no shared keys and no anonymous access: Terraform reaches it as the Operator through Entra ID (`use_azuread_auth = true`) with the Storage Blob Data Contributor role. No access key or SAS token ever goes in a backend block or any committed file.

Every task runs as the identity and subscription that `az login` selected. To use another subscription, set `ARM_SUBSCRIPTION_ID`. Log in as the same Operator identity on both Local Hosts: bootstrap grants the data role to whoever runs it, so applying as another identity would move the role to that identity.

## First run of the bootstrap root

This happens once, from either Local Host. The backend block points at the state account, which doesn't exist yet, so the first apply runs on local state and then moves that state into the account.

```sh
az login
mise run bootstrap:local    # writes the gitignored backend_override.tf (local state) and inits
mise run bootstrap:plan     # review the plan
mise run bootstrap:apply
mise run bootstrap:migrate  # deletes the override; answer "yes" to copy the state into the account
rm infra/bootstrap/terraform.tfstate infra/bootstrap/terraform.tfstate.backup
```

Delete the local state files only after the migration succeeds. Then check that another root can use the backend: `mise run platform:plan` should init against the state account and take the state lock. From then on, both Local Hosts run `bootstrap:plan` and `bootstrap:apply` against the remote state, with no files to copy between them.

The data role comes from the same apply that creates the account. The apply itself needs no data access, because the provider is set to make no storage data plane calls. Azure RBAC can take a few minutes to propagate, so if `bootstrap:migrate` fails with a 403, wait and rerun it.

## Later runs

```sh
mise run bootstrap:plan && mise run bootstrap:apply
```

## The platform root

The platform root creates `rg-ixian-forge-eastus2` and, inside it, the serverless-only Databricks workspace `adb-ixian-forge` (ADR-0001). The workspace goes through the `azapi` provider, because `azurerm_databricks_workspace` has no compute-mode argument. It has no VNet and no managed resource group, and it uses Databricks-managed default storage. The Operator reviews the plan and applies it:

```sh
mise run platform:plan      # inits against the remote backend; review the plan
mise run platform:apply
terraform -chdir=infra/platform output workspace_url
```

The first workspace in the tenant also creates the Databricks account. Open `workspace_url` and sign in with Entra ID. Unity Catalog assigns the `eastus2` metastore to the workspace automatically: check it with `databricks metastores summary`, which should show `region` `eastus2`. (`metastores current` shows only the assignment: the metastore id and the default catalog.)

## Tests

```sh
mise run test
```

This runs the bootstrap and platform roots' `terraform test` suites against mock providers, plus the checks that every root's backend block is complete and holds no secret. `terraform test` keeps its own in-memory state and runs after `init -backend=false`, so it never reads or writes the remote state and needs no Azure login.

## Recovering bootstrap

Bootstrap's state lives in the account it manages. The account, its container and the resource group are guarded by `prevent_destroy`. Blob versioning and 30-day soft delete keep overwritten or deleted state recoverable. If the account itself is lost, recover bootstrap by recreating the account from local state or by importing it. A plain `apply` won't recover it.
