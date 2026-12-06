# No serverless egress control, so Sandboxes can be used

The workspace does not use serverless egress control (SEG). Its network policy stays at `FULL_ACCESS`. Databricks Sandbox does not integrate with SEG: Databricks advises against using Sandboxes in a workspace with SEG, and Sandbox egress isn't configurable. Running Cloud Agents in Sandboxes matters more to this setup than locking down serverless egress.

## Consequences

- Any serverless workload in the workspace, Cloud Agents included, can reach any internet host. The network is not a security boundary here.
- Identity and data are what limit damage:
  - Cloud Agents run as a dedicated service principal with no admin rights and only the grants they need, never as the owner.
  - The workspace holds no data that would be costly to leak or lose.
- The `FULL_ACCESS` policy is declared in Terraform as a named network policy bound to the workspace, not left as the account default, so turning SEG on shows up as drift.
- Sandboxes have an undocumented per-Sandbox `internet_access` switch (SDK and Terraform `databricks_sandbox`, December 2026). The design doesn't depend on it. Once it's documented, it could tighten Sandboxes that don't need the internet.
- Revisit if Databricks makes Sandboxes respect network policies.
