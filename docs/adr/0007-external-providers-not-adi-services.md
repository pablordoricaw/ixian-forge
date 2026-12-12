---
status: proposed
---

# Non-Anthropic models come from external providers, not ADI Services

On Azure Databricks, the non-Anthropic `system.ai` models (OpenAI, Gemini, Grok and others) come only through ADI Services, and ADI Services need an eligible account. A pay-as-you-go account isn't eligible, and only a commit contract would make it eligible, which this setup won't take on. So the workspace gets non-Anthropic models from external providers instead, each behind a Unity Gateway model provider service in `adb_ixian_forge`, with a model service on top that Smart Routing can use:

- **Microsoft Foundry** for OpenAI and Grok models, in the same Entra tenant and Azure subscription as the workspace.
- **Gemini Enterprise** (Vertex AI in a Google Cloud project) for the Gemini models.

The external models serve **Codex**, not Claude Code. Each Coding Agent speaks one model API: Claude Code the Anthropic Messages API, Codex the OpenAI Responses API. Unity Gateway won't translate a Messages request to an OpenAI model behind a model provider service: a model service in front of a Foundry deployment lists only OpenAI, MLflow and Codex API types, and a Messages request to it is refused (checked in #16). So Claude Code keeps the `system.ai` Claude models as its Smart Routing candidates, and the external models are Codex's.

This stays `proposed` until a spike (#16) shows Codex's Smart Routing really routes subagent tasks to a model behind a model provider service. The release notes added that as a Beta on 2026-11-18, but an older limitation on the spending page restricts Smart Routing candidates to `system.ai`.

## Considered Options

- **ADI Services**: not available. The [ADI Services docs](https://docs.databricks.com/adi) require "ADI Services eligibility and enablement", and the only route is a Marketplace listing an account admin enables by hand. No Terraform resource, settings v2 key, Databricks SDK call or documented API enables them (checked 2026-12-12 against provider 1.146.0 and 1.147.1, SDK 0.175.0 and CLI 1.30.0; details in #14). The listing isn't offered to this account: `databricks consumer-listings search "ADI"` returns nothing, and it isn't among the Staff Picks. Genie One confirmed a pay-as-you-go account isn't eligible.
- **Amazon Bedrock**: rejected. It offers about the same OpenAI and Grok models as Foundry, no Gemini, and from an Azure workspace it needs long-lived AWS access keys.
- **The Gemini API through a custom OpenAI-compatible provider service**: held in reserve. It is quicker to set up than a Google Cloud project, but it goes through Google's OpenAI-compatibility layer and AI Studio's terms.
- **An aggregator (OpenRouter, Vercel AI Gateway)**: rejected. One key covers every model, but it adds a third party that sees every prompt.
- **Moving to Databricks on AWS**, where the AWS supported-models page names no eligibility step for these models: rejected for now. It means rebuilding every Terraform root and replacing ADR-0001, ADR-0003, ADR-0004 and ADR-0005, and the eligibility of a pay-as-you-go AWS account was never checked. Revisit it if the spike fails.

## Consequences

- External models are billed by Azure and Google Cloud, not Databricks. The `unity-gateway-monthly` budget doesn't cap those tokens, so external spend needs its own limit. The Operator sets those limits in Unity Gateway, not as Azure or Google Cloud budgets (decided in #16).
- The provider services live in `adb_ixian_forge`, not `system.ai`, so only principals granted `EXECUTE` on them can use them. Unlike `system.ai`, no `account users` grant opens them to everyone.
- Foundry can authenticate with an Azure Unity Catalog service credential, so it needs no stored key. Gemini Enterprise needs a Google service account key or API key stored in the provider service. It never goes in a committed file or in Terraform state.
- Gemini 4 Hydrogen needs a global endpoint, and the Gemini Enterprise provider service asks for a region. The spike finds out whether it accepts `global`.
- Each new candidate model still joins Smart Routing only by being named exactly in the Coding Agent Configuration, and only for an agent whose API the model serves. A model service's `supported_api_types` says which: `anthropic/v1/messages` for Claude Code, `codex/v1/responses` for Codex.
- The Coding Agent Configuration enables two agents, Claude Code (the default) and Codex, each with its own candidates.
