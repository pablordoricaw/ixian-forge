---
status: accepted
---

# Break-glass tenant user for the Databricks account

The Operator signs in with a personal Microsoft account, an external member of the Entra tenant. The Databricks account console (`accounts.azuredatabricks.net`) picks the tenant from the email, and for a personal account that is Microsoft's consumer tenant, so sign-in fails ("Selected user account does not exist in tenant 'Microsoft Services'"). The workspace works because its URL is bound to the tenant. So a cloud-only member user, `breakglass@pabloordoricawhotmail.onmicrosoft.com`, is created by hand, is briefly made Global Administrator so Databricks makes it the first account admin, and through it the Operator's personal account was made account admin. From then on the Operator does everything as the personal account, and the break-glass user is kept only to recover account admin.

## Considered Options

- **Switch the Operator to a tenant member user**: rejected. One console doesn't justify moving every login, the state data role and the workspace admin to a new identity.
- **The Operator's personal account alone**: it can't sign in to the account console in a browser, so it can't establish the first account admin. Once it was made account admin, it reaches the account API (see Consequences).

## Consequences

- The break-glass user is not managed by Terraform. Terraform would need tenant-wide Entra admin rights to create a Global Administrator, for a step done once.
- It keeps Global Administrator only until Databricks has made it account admin. Databricks account admin is a Databricks role, not an Entra one, so it survives removing the Entra role, and the Operator is already a Global Administrator for Entra emergencies.
- Its password lives only in the Operator's password manager, and it signs in with MFA. It is not used day to day.
- Account-admin work (the ADR-0002 network policy, account groups as Unity Catalog principals, budgets) runs as the Operator through the account API: the Databricks CLI and the account-level `databricks` Terraform provider with `auth_type = azure-cli`. The tenant must be pinned (`azure_tenant_id`, or `ARM_TENANT_ID`). Without it the token is requested from the `common` tenant and fails the same way the browser does. Tested December 2026: `databricks account users list` succeeds as the Operator.
- The Operator reaches the account console in the browser from inside the workspace, not from the bare URL: the workspace sign-in is bound to the tenant.
- The break-glass user is needed only if the Operator loses account admin, or there is no workspace to reach the console from. It stays an account admin for that.
- The account holds two users for the Operator's one Entra identity: `pablo_ordoricaw@hotmail.com`, created at first workspace sign-in from the email claim, and `pablo_ordoricaw_hotmail.com#ext#@...`, its Entra user principal name, which appeared after the console granted the Operator roles (the trigger is unconfirmed). Sign-ins resolve to the first one, which holds the roles. Grants go to it, never to the `#ext#` user.
