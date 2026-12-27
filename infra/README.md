# Terraform roots

| Root | State key | What it holds |
| --- | --- | --- |
| [bootstrap](bootstrap/) | `bootstrap.tfstate` | `rg-ixian-forge-tfstate` and the `stixianforgetfstate` state account |
| [platform](platform/) | `platform.tfstate` | `rg-ixian-forge-eastus2`, the serverless-only `adb-ixian-forge` workspace, and the Microsoft Foundry resource with its model deployments and access connector |
| [account](account/) | `account.tfstate` | The `np-full-access` network policy, account previews, the `sp-cloud-agents` service principal, the Unity Gateway budget and the `metastore-admins` group that owns the metastore |
| [workspace](workspace/) | `workspace.tfstate` | Workspace settings (personal access tokens off, legacy access disabled), workspace previews, the agent schemas, the SQL warehouse, the Foundry model provider service and model services, the Anthropic model provider service and model services, the Gemini Enterprise model provider service and model services, and what `sp-cloud-agents` may use |
| [gcp](gcp/) | `gcp.tfstate` | The Google Cloud project that serves Gemini: its billing link, Vertex AI and the service account Unity Gateway calls it as |

State lives in the `tfstate` container of `stixianforgetfstate`, in its own resource group, so tearing the platform down can never delete state. Each root's committed `backend "azurerm"` block names the full backend (ADR-0003). The account accepts no shared keys and no anonymous access: Terraform reaches it as the Operator through Entra ID (`use_azuread_auth = true`) with the Storage Blob Data Contributor role. No access key or SAS token ever goes in a backend block or any committed file.

Every task runs as the identity and subscription that `az login` selected. To use another subscription, set `ARM_SUBSCRIPTION_ID`. Log in as the same Operator identity on both Local Hosts: bootstrap grants the data role to whoever runs it, so applying as another identity would move the role to that identity.

## Bring-up order

A fresh setup comes up in this order. Each step needs the one before it.

1. [Bootstrap root](#first-run-of-the-bootstrap-root): the state account.
2. [Platform root](#the-platform-root): the workspace, which also creates the Databricks account.
3. [Databricks account admin](#databricks-account-admin): manual, done once, after the Operator has signed in to the workspace. The Operator becomes account admin and gets a CLI account profile.
4. [Account root](#the-account-root): account-level configuration, as the Operator through the account API.
5. [Gemini Enterprise](#gemini-enterprise): the gcp root, then only the schemas from the workspace root, then the service account key, made by hand. The workspace root needs the project ID and the key.
6. [Workspace root](#the-workspace-root): workspace settings, previews, the SQL warehouse, the model services and the [Cloud Agents' access](#what-cloud-agents-may-use), as the Operator through the workspace API.
7. [Unified Tracing](#unified-tracing) and the [usage dashboard](#usage-dashboard): manual, done once, after the workspace root has created the `observability` schema and the warehouse.
8. The Coding Agent Configuration and the Local Hosts: [agents/README.md](../agents/README.md).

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

The platform root also creates the Microsoft Foundry side of the first external model provider (ADR-0007), described in [Microsoft Foundry](#microsoft-foundry).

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

## The account root

The account root configures the Databricks account as the Operator, who is account admin. It needs the `adb-pablordoricaw-account` profile from the previous step on the Local Host it runs from: the provider takes the account ID and the pinned tenant from that profile and authenticates through the Azure CLI (ADR-0005), so neither is committed. It finds `adb-ixian-forge` by name in the account, so it fails if the platform root hasn't run.

Its code is grouped into child modules, all in one state:

| Module | What it holds |
| --- | --- |
| [network_policy](account/modules/network_policy/) | `np-full-access`, a named network policy with `FULL_ACCESS` egress, bound to the workspace (ADR-0002). Turning on serverless egress control shows up as drift. |
| [previews](account/modules/previews/) | Account previews through the settings v2 API: Enhanced Unity Gateway (`ai_gateway_v2_preview`), Smart Routing (`smart_routing`) and TypeSafe AI Models (`enable_typesafe_ai_models`) are on. TypeSafe AI, Inc.'s own terms, not Databricks', cover what is sent to its models. |
| [identities](account/modules/identities/) | `sp-cloud-agents`, the Databricks-managed service principal Cloud Agents run as. It has no Entra app registration and no admin role, and is a plain user of the workspace. |
| [metastore](account/modules/metastore/) | The account group `metastore-admins`, with the Operator as its only member, owns the `eastus2` metastore Databricks created with the workspace (ADR-0006). The root imports the metastore only for that, and `prevent_destroy` stops Terraform from deleting or replacing it. Never delete or rename the module call: that would destroy the metastore with the guard gone. ADR-0006 gives the `removed` block to use instead. |
| [budget](account/modules/budget/) | `unity-gateway-monthly`, the budget on all Unity Gateway spend in the account and the only cost guardrail. It emails the Operator at $500 a month. At $1000 a month it blocks further Unity Gateway requests and emails the Operator again. |

```sh
az login
mise run account:plan       # review the plan
mise run account:apply
mise run account:plan       # a second plan should show no changes
```

A preview's settings v2 key comes from the settings metadata endpoint, which lists every preview with its `display_name`:

```sh
databricks api get /api/2.1/accounts/<account id>/settings-metadata -p adb-pablordoricaw-account
```

The OAuth secret of `sp-cloud-agents` is not created in Terraform, so no credential ever lands in state. `mise run agents:sandbox:secret` creates a short-lived one ([the Modal Sandbox Host](../agents/modal-sandbox-host/README.md)).

The first plan after the `metastore` module was added imports the metastore and should show one change to it: `owner` to `metastore-admins`. If it shows any other attribute of `databricks_metastore.this` changing, don't apply: declare the value the metastore reports instead (ADR-0006).

### The Unity Gateway budget

Budget alerts go to the address the Operator signed in to `az` as (`az account show --query user.name`). `account:plan` passes it to Terraform as `TF_VAR_operator_email`. To send alerts somewhere else, set `TF_VAR_operator_email` before planning. A budget's email target must be a real mailbox, so check that the address `az` reports is one.

The hard cap uses the budget's Block usage action, which is Beta. Enforcement is approximate. Requests already in progress when spend reaches $1000 are not interrupted, so the month can end a little over $1000. Unity Gateway can also block a little early. Provisioned throughput, and traffic sent straight to a Model Serving endpoint instead of through Unity Gateway, is not counted. After an apply, check the budget in the account console under **Usage** > **Budgets**, or with:

```sh
databricks account budgets list -p adb-pablordoricaw-account
```

To lift a block before the month ends, raise the $1000 threshold in [modules/budget/main.tf](account/modules/budget/main.tf), along with its test (`tests/budget.tftest.hcl`) and this section, then plan and apply. Don't edit the budget in the console, or the next plan will show drift.

## The workspace root

The workspace root configures `adb-ixian-forge` as the Operator, who is workspace admin. It finds the Foundry access connector by name in Azure, so it fails if the platform root hasn't run. It finds `sp-cloud-agents` by name, so it fails if the account root hasn't run. It runs as the identity and subscription `az login` selected, like the Azure roots. It takes the Google Cloud project from `gcloud config get-value project`, and its Gemini services need the [service account key](#the-service-account-key) in place first. It also needs the workspace profile in `~/.databrickscfg` on the Local Host it runs from. The provider takes the workspace URL from that profile, so it isn't committed. The profile signs in with Databricks OAuth through Entra ID, never with a personal access token. Create it once while logged in to the workspace in the browser:

```sh
databricks auth login --host "$(terraform -chdir=infra/platform output -raw workspace_url)" --profile adb-ixian-forge
```

Its code is grouped into child modules, all in one state:

| Module | What it holds |
| --- | --- |
| [settings](workspace/modules/settings/) | Personal access tokens are off (`enableTokensConfig`), so the only ways in are Entra OAuth (the Operator, `ug`, `omni`) and OAuth for service principals. Legacy access is disabled (`disable_legacy_access`): no direct Hive metastore access, no fallback mode on external locations and no Databricks Runtime before 13.3 LTS. |
| [previews](workspace/modules/previews/) | Workspace previews through the settings v2 API: Omnigent (`omnigents`) and Unity Gateway Managed Configuration (`unity_gateway_managed_config`, needed to publish the Coding Agent Configuration) are on. |
| [schemas](workspace/modules/schemas/) | Schemas in `adb_ixian_forge`: `observability` for Unified Tracing, `mcps` and `skills` for the Coding Agents' own MCP services and skills (both empty for now), `models` for the Unity Gateway services in front of external model providers, and `agent_secrets` for Cloud Agents' secrets. |
| [warehouse](workspace/modules/warehouse/) | `wh-ixian-forge`, the one SQL warehouse: serverless, 2X-Small, one cluster, and it stops after 5 idle minutes. It serves the Operator's own queries and the [usage dashboard](#usage-dashboard). |
| [foundry](workspace/modules/foundry/) | The Unity Gateway side of Microsoft Foundry: the `ac-ixian-forge-foundry` service credential, the `microsoft_foundry` model provider service, one model service per Foundry model, and `EXECUTE` on all of them for the Operator. See [Microsoft Foundry](#microsoft-foundry). |
| [anthropic](workspace/modules/anthropic/) | The `anthropic_subscription` model provider service, a model service for each of its models (`adb_ixian_forge.models.claude-opus-5-6`, `claude-sonnet-5-6` and `claude-haiku-5-5`), and `EXECUTE` on all of them for the Operator. The provider service relays each caller's own Claude subscription (Pro, Max, Team or Enterprise), so it stores no credential, and the subscription's limits apply. It serves only requests that carry a Claude login, such as `ug claude`, so not a service principal's. |
| [gemini](workspace/modules/gemini/) | Gemini Enterprise (ADR-0007): the `gemini_enterprise` model provider service, a model service for each Gemini 4 model (`adb_ixian_forge.models.gemini-4-argon`, `gemini-4-carbon`, `gemini-4-hydrogen` and `gemini-4-neon`), and `EXECUTE` on all of them for the Operator. See [Gemini Enterprise](#gemini-enterprise). |
| [cloud_agents](workspace/modules/cloud_agents/) | What `sp-cloud-agents` may use: Workspace access, which Omnigent needs, the three Foundry model services, and the `agent_secrets` schema, whose secrets are granted one by one. See [What Cloud Agents may use](#what-cloud-agents-may-use). |

```sh
az login
mise run workspace:plan     # review the plan
mise run workspace:apply
mise run workspace:plan     # a second plan should show no changes
```

After the apply, check that personal access tokens are really off, and that `<workspace_url>/omnigent` loads:

```sh
databricks api get /api/2.1/settings/enableTokensConfig -p adb-ixian-forge   # boolean_val.value should be false
databricks tokens create --lifetime-seconds 300 -p adb-ixian-forge         # should be refused
```

`enableTokensConfig` is the only setting in either root declared `false`. The provider has had bugs that dropped a `false` from the request, which would leave tokens on and show drift on every plan. So check the setting itself, and don't skip the second plan.

A preview's settings v2 key comes from the settings metadata endpoint, which lists every preview with its `display_name`. It is paged, so follow `next_page_token`:

```sh
databricks api get "/api/2.1/settings-metadata?page_size=200" -p adb-ixian-forge
```

### Unified Tracing

Unity Gateway writes every Coding Agent's traces to one table, `adb_ixian_forge.observability.unity_gateway_otel_spans`. Pointing it there is a manual step: no Terraform resource, Databricks SDK call or documented API covers it (checked December 2026 against provider 1.146.0, SDK 0.173.0 and CLI 1.30.0). It happens once per metastore, after the workspace root has created the schema.

1. Be a metastore admin, with `USE CATALOG`, `USE SCHEMA` and `CREATE TABLE` on `adb_ixian_forge.observability`. The Operator is one through `metastore-admins` once the account root has run: `databricks metastores summary -p adb-ixian-forge` should show `owner` `metastore-admins`.
2. In the workspace, open **Unity Gateway** > **Observability** > **Traces** > **Configure tracing**. (The workspace's settings metadata calls it **Govern** > **Traces** > **Set up tracing**: the menu has moved before.)
3. Select the catalog `adb_ixian_forge` and the schema `observability`, then **Save**. Databricks creates `unity_gateway_otel_spans`, so the table must not exist beforehand.

It also needs the account's Enhanced Unity Gateway preview (the account root) and Zerobus Ingest, which is on by default. Check the table exists:

```sh
databricks tables get adb_ixian_forge.observability.unity_gateway_otel_spans -p adb-ixian-forge
```

Read the latest spans in the SQL editor on `wh-ixian-forge`:

```sql
SELECT time, service_name, name, status.code, attributes
FROM adb_ixian_forge.observability.unity_gateway_otel_spans
WHERE date >= current_date() - INTERVAL 1 DAY
ORDER BY time DESC
LIMIT 50;
```

Only the table's owner can query it until `SELECT` is granted. Databricks doesn't manage the table's lifecycle, and the schema has no `force_destroy`, so Terraform refuses to destroy it while the table is there.

### Usage dashboard

Databricks has a [built-in Unity Gateway dashboard](https://learn.microsoft.com/en-us/azure/databricks/ai-gateway/usage-tracking#built-in-usage-dashboard) for usage, spend, coding agent sessions and performance, over the `system.ai_gateway` tables. An account admin creates it by hand, once, after the workspace root has created the warehouse:

1. In the workspace, open **Unity Gateway** > **Govern** > **Create Usage Dashboard**.
2. Choose **Account usage** and **Individual data permission**. This workspace is the gateway for all of the Operator's AI coding, so the account view covers the same usage.
3. Turn **Automatic updates** on and **Scheduled data refresh** off: the refresh would start the warehouse every six hours.
4. Click **Setup & publish**. It takes the default SQL warehouse, which should be `wh-ixian-forge`.

Then open it with **Govern** > **Usage Dashboard**. It covers the external models too: `system.ai_gateway.external_model_spend` holds the estimated cost of the Foundry, Anthropic and Gemini models (checked 2026-12-26).

### Microsoft Foundry

Microsoft Foundry is the first external model provider (ADR-0007): OpenAI `gpt-6.1-sol` (`2026-09-29`), `gpt-6-astra` (`2026-09-03`) and `gpt-6-luna` (`2026-09-22`), for Codex. They aren't Claude Code's: Unity Gateway won't translate Claude Code's Anthropic Messages requests to them (#16, ADR-0007). The `gpt-6.2` models aren't offered in East US 2 yet (checked 2026-12-12), so these are the newest that are. It spans two roots, and nothing in it is an API key:

| Root | What it holds |
| --- | --- |
| platform | `aif-ixian-forge`, a Foundry (`AIServices`) resource with key auth off, and a deployment for each model, named after it (GlobalStandard, 250K tokens a minute each, which is the subscription's whole quota, no automatic version upgrades). `ac-ixian-forge-foundry`, a Databricks access connector whose system-assigned managed identity holds Cognitive Services OpenAI User on the Foundry resource. |
| workspace | The Unity Catalog service credential `ac-ixian-forge-foundry` (that managed identity). The model provider service `adb_ixian_forge.models.microsoft_foundry`, which authenticates with the service credential and exposes only those three deployments. A model service for each, `adb_ixian_forge.models.gpt-6-1-sol`, `gpt-6-astra` and `gpt-6-luna` (periods aren't allowed in the id), with exactly one destination and no fallback, because Smart Routing, off for now, ignores fallbacks. The Operator holds `EXECUTE` on all of them, and `USE CATALOG` and `USE SCHEMA` on their parents: Unity Gateway doesn't count the `USE CATALOG` the workspace-local `_workspace_users_` group holds. |

The Foundry resource goes through `azapi`, like the workspace: `azurerm_cognitive_account` reads both access keys into state even with key auth off. With `disableLocalAuth` the keys can't call the models, and `azapi` stores nothing from the response, so no key is in state. A model provider service can't switch between credential and key auth after it is created.

Apply the platform root, then the workspace root, then publish the Coding Agent Configuration: `agents:publish` refuses a model the Operator lacks `EXECUTE` on.

```sh
mise run platform:plan && mise run platform:apply
mise run workspace:plan && mise run workspace:apply
mise run agents:publish
```

Foundry tokens are billed by Azure, not Databricks, and ADR-0007 notes the `unity-gateway-monthly` budget doesn't cap them. There is no Azure budget on the Foundry resource: the Operator sets up spend limits in Unity Gateway instead.

#### The live test

Check these in order after changing the Foundry models. For #16, the models answered and their traces landed. The first was checked on 2026-12-12: every model service lists `codex/v1/responses` and `openai/v1/responses` but not `anthropic/v1/messages`, and a Messages request is refused. That is why the models are Codex's.

1. **Does Unity Gateway serve the models over the Codex Responses API?** Each model service lists what it serves:

   ```sh
   for id in gpt-6-1-sol gpt-6-astra gpt-6-luna; do
     databricks ai-gateway get-model-service "model-services/adb_ixian_forge.models.$id" -p adb-ixian-forge -o json | jq -c '{name, supported_api_types}'
   done
   ```

   Each must include `codex/v1/responses`.
2. **Does a request reach Foundry?** This also checks the `base_url`, whose format the docs don't give. Send one small request the way `ug codex` does:

   ```sh
   databricks api post /ai-gateway/codex/v1/responses -p adb-ixian-forge \
     --json '{"model":"adb_ixian_forge.models.gpt-6-1-sol","max_output_tokens":16,"input":"Reply with the single word: pong"}'
   ```

   A privilege error means a grant is missing: the caller needs `EXECUTE` on the model service, `USE SCHEMA` on `adb_ixian_forge.models` and `USE CATALOG` on `adb_ixian_forge`. A 404 from Foundry means the `base_url` is wrong: the module uses the resource's Foundry endpoint with no path, `https://aif-ixian-forge.services.ai.azure.com`, and all three models answer through it (checked on 2026-12-24). With `https://aif-ixian-forge.openai.azure.com/openai/v1`, every request got a 404 "Resource not found". Changing the `base_url` is an update, not a replacement. A wrong deployment name gives `DeploymentNotFound` instead.
3. **Traces.** Launch `ug codex` (Codex CLI 0.171.0 or later) and send it a prompt. Find the request in `system.ai_gateway.usage` (provider-service traffic is logged there, but the docs don't say which `service_type` a request through a model service gets, so don't filter on it), then look for it in `adb_ixian_forge.observability.unity_gateway_otel_spans`.

Smart Routing isn't part of the test. Databricks blocks `system.ai.openjev-qwen35-4b`, the model that makes its routing decisions, so it is off for both agents (ADR-0007, #16).

### Gemini Enterprise

Gemini comes from Vertex AI in a Google Cloud project in the Operator's personal account, behind a Unity Gateway model provider service (ADR-0007). It takes two roots and one key made by hand: the gcp root, the schemas from the workspace root, the key, then the rest of the workspace root.

Install the Google Cloud CLI first. Like `az`, it isn't pinned in `mise.toml`.

#### The gcp root

The gcp root creates the project, links it to the Operator's billing account, enables Vertex AI and IAM, and creates `sa-unity-gateway`, the service account the key belongs to. Its only role is `geminiCaller`, a custom role that can call models (`aiplatform.endpoints.predict`) and nothing else. State goes in the Azure state account like every other root, so `az login` is needed too.

Neither the project ID nor the billing account ID is committed. Choose a project ID (6 to 30 characters, lowercase, globally unique), then:

```sh
az login
gcloud auth login
gcloud auth application-default login   # the google provider signs in with these
gcloud config set project <project id>  # the project doesn't exist yet: gcloud warns, and that's expected
mise run gcp:plan                        # review the plan
mise run gcp:apply
mise run gcp:plan                        # a second plan should show no changes
```

`gcp:plan` takes the project from `gcloud config get-value project` and the billing account from the first open one `gcloud billing accounts list` shows. To use others, set `TF_VAR_project_id` and `TF_VAR_billing_account`. The project has `deletion_policy = "PREVENT"`, so Terraform refuses to delete it.

The root declares no Google Cloud budget: every model budget lives in Unity Gateway. Whether the `unity-gateway-monthly` budget counts Gemini tokens, which Google bills, is still open (#18). Until that's settled, no budget covers Gemini spend.

#### The service account key

From an Azure workspace the Gemini Enterprise provider service needs a stored key: service credentials work only on GCP-hosted workspaces. Its field is called `api_key`, but it takes a **service account JSON key**. With a Google API key the services deploy, and then every request fails with "The Vertex AI service account credential is invalid" (#17).

ADR-0007 keeps the key out of Terraform state, so the Operator creates it by hand for `sa-unity-gateway`. The secret goes in the `adb_ixian_forge.models` schema, which the workspace root creates together with the services that need the secret. So on a fresh setup, create only the schemas first, once the `adb-ixian-forge` CLI profile exists ([The workspace root](#the-workspace-root)):

```sh
TF_CLI_ARGS_plan="-target=module.schemas" mise run workspace:plan   # only the five schemas
mise run workspace:apply
```

Terraform warns that targeting isn't for routine use. That's expected: this is the only time to use it.

Then create the key. It goes straight into a Unity Catalog secret, never into a file or onto a command line: `printf` is a shell builtin, and `jq` reads the key from stdin.

```sh
project="$(gcloud config get-value project)"
key="$(gcloud iam service-accounts keys create - \
  --iam-account="sa-unity-gateway@$project.iam.gserviceaccount.com" \
  --project="$project")"
printf '%s' "$key" \
  | jq -Rs '{name: "gemini_enterprise_api_key", catalog_name: "adb_ixian_forge", schema_name: "models", value: .,
    comment: "Service account JSON key for the gemini_enterprise model provider service (sa-unity-gateway)."}' \
  | databricks secrets-uc create-secret --json @/dev/stdin -p adb-ixian-forge
unset key
```

The key doesn't expire by default. What limits it is the account's role, which can only call models. The Operator owns the secret, and so keeps `READ SECRET` on it, which the provider service's owner needs. Callers only need `EXECUTE` on the services. Check it exists, without its value, with `databricks secrets-uc get-secret adb_ixian_forge.models.gemini_enterprise_api_key -p adb-ixian-forge`.

To rotate the key, run the same commands with this in place of the `create-secret` line:

```sh
  | databricks secrets-uc update-secret adb_ixian_forge.models.gemini_enterprise_api_key value,comment \
      --json @/dev/stdin -p adb-ixian-forge
```

Unity Gateway doesn't pick up the new value everywhere at once: for a while, some requests still use the old one. Delete the old key (`gcloud iam service-accounts keys delete`) only once requests stop failing. A playground chat may need a reset.

#### The Gemini services

`mise run workspace:plan` (which takes the project the same way `gcp:plan` does) and `mise run workspace:apply` then create:

- `adb_ixian_forge.models.gemini_enterprise`, the model provider service. It calls the project's Vertex AI in the `global` region with the key from the secret, and exposes only the four Gemini 4 models, with the native API types `gemini/v1/generateContent` and `gemini/v1/streamGenerateContent`. It forwards query parameters to Google, which streaming needs, but no headers or unmanaged paths.
- A model service for each: `adb_ixian_forge.models.gemini-4-argon`, `gemini-4-carbon`, `gemini-4-hydrogen` and `gemini-4-neon`, with exactly one destination and no fallback.
- `EXECUTE` for the Operator on all of them.

All four models answer in the project's `global` location when called directly as the Operator (checked 2026-12-26). That includes Carbon and Neon, which Google limits to verified enterprise customers. Gemini 4 Helium isn't available: Google returns a 404 for it.

The live test (#17, 2026-12-26) found:

- **`region: global` works**, though the Databricks docs only give a single region as an example.
- **The native API types are `gemini/v1/generateContent` and `gemini/v1/streamGenerateContent`.** The Databricks docs don't name them. The first comes from `ug`'s source, the second from the gateway's error when a client streams and it isn't listed.
- **Streaming clients need query parameters forwarded.** Pi asks for server-sent events with `?alt=sse`. With `forward_query_parameters` off, Google streams a JSON array instead and Pi fails with "Incomplete JSON segment at the end". The setting is all or none, so every query parameter a caller sends reaches Google.
- **Tool use works through the gateway.** With direct streaming requests, all four models called a tool and used its result.
- **Pi can use them.** With Pi 1.11.0, all four models read a file with Pi's `read` tool and answered from it. Editing files, running commands and long sessions weren't tried.
- **Codex and Claude Code can't use them.** Each model service serves `gemini/v1/generateContent`, `gemini/v1/streamGenerateContent` and `mlflow/v1/chat/completions`. A Codex Responses request is refused ("Unsupported combination of api_type=openai/v1/responses and native_api_types=[gemini/v1/generateContent,gemini/v1/streamGenerateContent]"), and so is a Claude Code Messages request, with `api_type=anthropic/v1/messages`.

The provider type can't be changed after creation, and an update can't switch between key and credential authentication.

The Coding Agent Configuration doesn't name them: `ug` can't give them to Pi yet, so [agents/README.md](../agents/README.md#pi) sets Pi up without it.

### What Cloud Agents may use

Cloud Agents run as `sp-cloud-agents`, with only the access they need (ADR-0002). The [cloud_agents](workspace/modules/cloud_agents/) module declares it (#10):

| On | Privileges |
| --- | --- |
| The workspace | Workspace access (the `workspace-access` entitlement) |
| `adb_ixian_forge` | `USE CATALOG` |
| `adb_ixian_forge.models` | `USE SCHEMA` |
| `adb_ixian_forge.models.gpt-6-1-sol`, `gpt-6-astra` and `gpt-6-luna` | `EXECUTE` |
| `adb_ixian_forge.agent_secrets` | `USE SCHEMA` |
| Each secret in `agent_secrets`, once it exists | `READ SECRET` ([added with the secret](#store-a-secret-for-cloud-agents)) |

Workspace access is what lets `sp-cloud-agents` use Omnigent. The account root assigns the principal to the workspace, but that gives it no entitlement. Both smaller steps failed live (checked 2026-12-27):

- With no entitlement, even `databricks current-user me` is refused: "This API is disabled for users without the databricks-sql-access or workspace-access or workspace-consume entitlements".
- With Consumer access, sign-in works but the Omnigent API (`/api/2.0/omnigent`) is refused: "This API is disabled for users without the workspace-access entitlement".

**Workspace access allows more than Cloud Agents need.** It [lets them create](https://learn.microsoft.com/en-us/azure/databricks/security/auth/entitlements) notebooks, jobs, models and pipelines. Those can start serverless compute, which costs money, and the `unity-gateway-monthly` budget doesn't cover it: that budget counts and blocks only Unity Gateway spend. No other budget is declared here.

Terraform owns all of the principal's entitlements, so the next apply undoes one added by hand.

The `agent_secrets` schema starts empty, and Terraform grants no secret in it yet. `READ SECRET` has to go on each secret: Databricks refused it on the schema with "Privilege READ SECRET is not applicable to this entity", though the metastore is on the current privilege model, 1.0 (checked 2026-12-27). The [Databricks docs](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/manage-privileges/privileges) say a schema grant works.

Put only secrets meant for Cloud Agents in `agent_secrets`. The Gemini key stays in `models`, where they have no `READ SECRET`. Secret values are never in Terraform, which would keep them in state: the Operator stores them by hand.

Plan and apply from the repo root:

```sh
az login
mise run workspace:plan     # review the plan
mise run workspace:apply
```

#### Store a secret for Cloud Agents

No lasting credential is stored yet (#10). `READ SECRET` on a single secret does work here: it was granted by hand on a test secret, and an agent signed in as `sp-cloud-agents` then read it (2026-12-27). The Terraform grant below hasn't been applied yet.

The first secret will be the agents' GitHub credential. Store it by hand before adding its grant, because a grant on a missing secret fails. The [Modal Sandbox Host](../agents/modal-sandbox-host/README.md) looks for it under this name. `read` keeps the value off the screen and out of the shell history:

```sh
read -rs token   # paste the credential, then press Enter
printf '%s' "$token" \
  | jq -Rs '{name: "github_credential", catalog_name: "adb_ixian_forge", schema_name: "agent_secrets", value: .,
    comment: "GitHub credential for Cloud Agents."}' \
  | databricks secrets-uc create-secret --json @/dev/stdin -p adb-ixian-forge
unset token
```

Then add its grant to [modules/cloud_agents/main.tf](workspace/modules/cloud_agents/main.tf):

```hcl
resource "databricks_grant" "github_credential_read" {
  secret     = "${var.agent_secrets_schema}.github_credential"
  principal  = data.databricks_service_principal.cloud_agents.application_id
  privileges = ["READ_SECRET"]
}
```

Add `databricks_grant.github_credential_read` to the list in the module's `outputs.tf`, and this line to the expected grants in `tests/cloud_agents.tftest.hcl`:

```hcl
"adb_ixian_forge.agent_secrets.github_credential" = tolist(["READ_SECRET"])
```

`tests/test_cloud_agents_grants.py` fails if a grant is missing from that output. Then plan and apply. From then on, a fresh setup must store the secret after creating the schemas and before the full apply, like [the Gemini key](#the-service-account-key).

#### Check the access

This only reads. Each line should show the privileges in the table and nothing more. Once a secret is stored, add it to the list as `secret/adb_ixian_forge.agent_secrets.<name>`:

```sh
sp="$(databricks service-principals list -p adb-ixian-forge \
  --filter 'displayName eq "sp-cloud-agents"' -o json | jq -r '.[0].applicationId')"
for object in catalog/adb_ixian_forge schema/adb_ixian_forge.models schema/adb_ixian_forge.agent_secrets \
  model_service/adb_ixian_forge.models.gpt-6-1-sol model_service/adb_ixian_forge.models.gpt-6-astra \
  model_service/adb_ixian_forge.models.gpt-6-luna; do
  databricks api get "/api/2.1/unity-catalog/permissions/$object" -p adb-ixian-forge \
    | jq -c --arg object "$object" --arg sp "$sp" \
      '{($object): [.privilege_assignments[]? | select(.principal == $sp) | .privileges[]]}'
done
databricks service-principals list -p adb-ixian-forge \
  --filter 'displayName eq "sp-cloud-agents"' -o json | jq -c '{entitlements: [.[0].entitlements[]?.value]}'
```

The last line should be `{"entitlements":["workspace-access"]}`.

This shows that the access is declared, not that a model answers or a secret can be read. Only a call signed in as `sp-cloud-agents` shows that.

#### Revoke them

Delete the `module "cloud_agents"` block from [main.tf](workspace/main.tf) and `tests/cloud_agents.tftest.hcl`, then plan and apply. The plan should destroy the module's grants and entitlement and nothing else: the schema and its secrets stay.

To cut off access at once, without waiting for a plan, remove the entitlement, `USE SCHEMA` on `agent_secrets`, which reading any secret in it needs, and `EXECUTE` on the models by hand, with `sp` set as above. Without an entitlement, the workspace should refuse its API calls:

```sh
sp_id="$(databricks service-principals list -p adb-ixian-forge \
  --filter 'displayName eq "sp-cloud-agents"' -o json | jq -r '.[0].id')"
databricks api patch "/api/2.0/preview/scim/v2/ServicePrincipals/$sp_id" -p adb-ixian-forge \
  --json '{"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
    "Operations": [{"op": "remove", "path": "entitlements", "value": [{"value": "workspace-access"}]}]}'
databricks api patch /api/2.1/unity-catalog/permissions/schema/adb_ixian_forge.agent_secrets -p adb-ixian-forge \
  --json "{\"changes\": [{\"principal\": \"$sp\", \"remove\": [\"USE_SCHEMA\"]}]}"
for id in gpt-6-1-sol gpt-6-astra gpt-6-luna; do
  databricks api patch "/api/2.1/unity-catalog/permissions/model_service/adb_ixian_forge.models.$id" -p adb-ixian-forge \
    --json "{\"changes\": [{\"principal\": \"$sp\", \"remove\": [\"EXECUTE\"]}]}"
done
```

The next apply puts them back unless the block is gone too. A secret that an agent has already read stays valid until it is replaced where it was issued.

### The Databricks Sandbox preview

The Databricks Sandbox preview isn't declared yet (issue #12), so Cloud Agents run on Modal (ADR-0008). Azure [lists `eastus2` as a Sandbox region](https://learn.microsoft.com/en-us/azure/databricks/resources/feature-region-support), but the settings metadata doesn't list the preview for this workspace, and its key, `lakebox`, is refused (checked December 2026):

```sh
databricks api get /api/2.1/settings/lakebox -p adb-ixian-forge
# Preview lakebox is being rolled out in phases and is not yet available for current workspace.
```

Declaring it now would fail every apply. Once that call returns a value, add `lakebox` to [modules/previews](workspace/modules/previews/main.tf) the way `omnigents` is declared, with its test.

## Tests

```sh
mise run test
```

This runs the bootstrap, platform, account, workspace and gcp roots' `terraform test` suites against mock providers, plus the checks that every root's backend block is complete and holds no secret. `terraform test` keeps its own in-memory state and runs after `init -backend=false`, so it never reads or writes the remote state and needs no Azure or Google Cloud login.

## Recovering bootstrap

Bootstrap's state lives in the account it manages. The account, its container and the resource group are guarded by `prevent_destroy`. Blob versioning and 30-day soft delete keep overwritten or deleted state recoverable. If the account itself is lost, recover bootstrap by recreating the account from local state or by importing it. A plain `apply` won't recover it.
