# Terraform roots

| Root | State key | What it holds |
| --- | --- | --- |
| [bootstrap](bootstrap/) | `bootstrap.tfstate` | `rg-ixian-forge-tfstate` and the `stixianforgetfstate` state account |
| [platform](platform/) | `platform.tfstate` | `rg-ixian-forge-eastus2` and the serverless-only `adb-ixian-forge` workspace |

State lives in the `tfstate` container of `stixianforgetfstate`, in its own resource group, so tearing the platform down can never delete state. Each root's committed `backend "azurerm"` block names the full backend (ADR-0003). The account accepts no shared keys and no anonymous access: Terraform reaches it as the Operator through Entra ID (`use_azuread_auth = true`) with the Storage Blob Data Contributor role. No access key or SAS token ever goes in a backend block or any committed file.

Every task runs as the identity and subscription that `az login` selected. To use another subscription, set `ARM_SUBSCRIPTION_ID`. Log in as the same Operator identity on both Local Hosts: bootstrap grants the data role to whoever runs it, so applying as another identity would move the role to that identity.

## Bring-up order

A fresh setup comes up in this order. Each step needs the one before it.

1. [Bootstrap root](#first-run-of-the-bootstrap-root): the state account.
2. [Platform root](#the-platform-root): the workspace, which also creates the Databricks account.
3. [Databricks account admin](#databricks-account-admin): manual, done once, after the Operator has signed in to the workspace. The Operator becomes account admin and gets a CLI account profile.
4. Account root: account-level configuration, as the Operator through the account API. Not built yet (issue #5).
5. Workspace root: workspace settings and previews. Not built yet (issue #7).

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

## Databricks account admin

Account-level work needs a Databricks account admin, and Databricks makes the first one only when an Entra ID Global Administrator signs in to the account console (`accounts.azuredatabricks.net`). The Operator's personal Microsoft account can't sign in there, so a break-glass tenant user does it and makes the Operator account admin (ADR-0005). This happens once per account, after the platform root and after the Operator has signed in to the workspace.

### Make the Operator account admin

1. In the Entra admin center, create the cloud-only member user `breakglass@<tenant>.onmicrosoft.com`. Keep its password in the Operator's password manager and register MFA for it.
2. Assign it the Global Administrator role.
3. In a private browser window, sign in as the break-glass user at `https://accounts.azuredatabricks.net`. Databricks makes it the first account admin.
4. In the account console, open **User management**, find the Operator's email-named user (the one the workspace sign-in created), and turn on **Account admin** under **Roles**.
   An `#ext#` user for the same identity may appear later. Never grant roles to it.
5. Remove the Global Administrator role from the break-glass user. It stays account admin, because that is a Databricks role. Don't delete the user: it is how account admin is recovered.

From then on the Operator reaches the account console from inside the workspace (user menu, **Manage account**), not from the bare URL.

### Find the account ID

The workspace publishes its account ID without authentication:

```sh
curl -s "$(terraform -chdir=infra/platform output -raw workspace_url)/.well-known/databricks-config"
```

It is the `account_id` field. The account console also shows it in the user menu.

### The CLI account profile

The account profile authenticates as the Operator through the Azure CLI, with the tenant pinned (ADR-0005). Databricks OAuth (U2M) signs in through the account console, so it is expected to fail the same way the browser does. Add the profile to `~/.databrickscfg`, with the tenant from `az account show --query tenantId -o tsv`:

```ini
[adb-pablordoricaw-account]
host            = https://accounts.azuredatabricks.net
account_id      = <account id>
auth_type       = azure-cli
azure_tenant_id = <tenant id>
```

Check it while logged in to `az` as the Operator:

```sh
databricks account workspaces list -p adb-pablordoricaw-account
```

It should list `adb-ixian-forge`. The account-level `databricks` Terraform provider authenticates the same way: `auth_type = "azure-cli"` and `azure_tenant_id` (or `ARM_TENANT_ID`).

## Tests

```sh
mise run test
```

This runs the bootstrap and platform roots' `terraform test` suites against mock providers, plus the checks that every root's backend block is complete and holds no secret. `terraform test` keeps its own in-memory state and runs after `init -backend=false`, so it never reads or writes the remote state and needs no Azure login.

## Recovering bootstrap

Bootstrap's state lives in the account it manages. The account, its container and the resource group are guarded by `prevent_destroy`. Blob versioning and 30-day soft delete keep overwritten or deleted state recoverable. If the account itself is lost, recover bootstrap by recreating the account from local state or by importing it. A plain `apply` won't recover it.
