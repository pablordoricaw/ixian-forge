# Committed backend config, and bootstrap state in the state account

Each Terraform root declares its full `azurerm` backend (resource group, storage account, container, key) in its committed `backend` block, even though this repo is public. The Operator applies from two Local Hosts, so where state lives has to reach both of them through git, not through a file that must be copied between laptops by hand. The bootstrap root starts on local state and moves its state into the storage account it created (`terraform init -migrate-state`) after its first apply, so it can also be run from either Local Host.

## Considered Options

- **Gitignored `*.tfbackend` partial config**: rejected. It keeps the storage account name out of the public repo, but every Local Host needs its own copy. A stale or missing copy points `init` at the wrong state or none, and generating the file needs the bootstrap state, which would live on only one Local Host.
- **Bootstrap kept on local state**: rejected. Its `terraform.tfstate` is gitignored and would exist on only one Local Host. From the other one, bootstrap would see empty state and try to recreate the state account.

## Consequences

- The storage account and resource group names are public. That is safe only because the account does not accept access by name alone: shared-key access and anonymous blob access are off, so the only way in is an Entra identity with an RBAC role on the account. Terraform reaches state as the Operator (`use_azuread_auth = true` after `az login`). The account stays reachable over the public endpoint, because the Local Hosts have no private network path to it (ADR-0001: no VNet).
- Backend blocks hold no secrets. An access key or SAS token never goes in a backend block or a committed file.
- Bootstrap's state lives in the account it manages. If that account is lost, bootstrap is recovered by recreating the account from local state or importing it, not by a plain `apply`.
