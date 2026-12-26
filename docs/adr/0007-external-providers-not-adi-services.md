---
status: accepted
---

# Coding Agent models come from external providers, not from Databricks

Each Coding Agent gets its models from an external provider, behind a Unity Gateway model provider service in `adb_ixian_forge`, with one model service per model on top. None come from `system.ai`:

- **Microsoft Foundry** for Codex, and for Pi outside the Coding Agent Configuration: OpenAI models, in the same Entra tenant and Azure subscription as the workspace.
- **Anthropic** for Claude Code: Claude models, relayed through the caller's own Claude subscription.
- **Gemini Enterprise** for Pi, outside the Coding Agent Configuration: Gemini models from Vertex AI, in the Operator's own Google Cloud project (#17).

Databricks' own models aren't available to this account, for two different reasons:

- **OpenAI, Gemini, Grok and others** come only through ADI Services, and ADI Services need an eligible account. A pay-as-you-go account isn't eligible, and only a commit contract would make it eligible, which this setup won't take on.
- **Claude** is refused with a 403 "Access to this model is disabled for your workspace. Your Databricks account may require verification or additional model-access approval" (#16). Only Databricks can lift it, and this account has no support plan that reaches them.

Claude Code and Codex each speak one model API: Claude Code the Anthropic Messages API, Codex the OpenAI Responses API. Pi speaks several, including the Responses API and Gemini's own. Unity Gateway won't translate a Messages request to an OpenAI model behind a model provider service: a model service in front of a Foundry deployment lists only OpenAI, MLflow and Codex API types, and a Messages request to it is refused (checked in #16). So an agent can use only the providers whose API it speaks: Anthropic serves Claude Code, Foundry serves Codex and Pi, and Gemini Enterprise serves Pi. Pi could speak the Messages API too, but the Anthropic provider service refuses requests that don't carry a Claude login (#17).

This ADR first covered only non-Anthropic models, and waited on Smart Routing to be accepted. The spike (#16) showed the provider services work for Claude Code and Codex, with their traces in Unified Tracing. It couldn't test Smart Routing, because the model that makes its routing decisions, `system.ai.openjev-qwen35-4b`, is refused with the same 403 as Claude. External providers are worth having without it, so the decision no longer depends on it, and Smart Routing is off for Claude Code and Codex.

## Considered Options

For the non-Anthropic models:

- **ADI Services**: not available. The [ADI Services docs](https://docs.databricks.com/adi) require "ADI Services eligibility and enablement", and the only route is a Marketplace listing an account admin enables by hand. No Terraform resource, settings v2 key, Databricks SDK call or documented API enables them (checked 2026-12-12 against provider 1.146.0 and 1.147.1, SDK 0.175.0 and CLI 1.30.0; details in #14). The listing isn't offered to this account: `databricks consumer-listings search "ADI"` returns nothing, and it isn't among the Staff Picks. Genie One confirmed a pay-as-you-go account isn't eligible.
- **Gemini Enterprise** (Vertex AI in a Google Cloud project), for the Gemini models: set up in #17 and used by Pi, outside the Coding Agent Configuration because `ug` doesn't pass Pi the models it names. Claude Code and Codex don't use it. Unity Gateway serves Gemini over its own API and Chat Completions, not the Messages API Claude Code speaks or the Responses API Codex speaks.
- **Amazon Bedrock**: rejected. It offers about the same OpenAI and Grok models as Foundry, no Gemini, and from an Azure workspace it needs long-lived AWS access keys.
- **The Gemini API through a custom OpenAI-compatible provider service**: held in reserve. It is quicker to set up than a Google Cloud project, but it goes through Google's OpenAI-compatibility layer and AI Studio's terms.
- **An aggregator (OpenRouter, Vercel AI Gateway)**: rejected. One key covers every model, but it adds a third party that sees every prompt.

For the Claude models:

- **`system.ai` Claude models**: the first choice, and blocked as above. If Databricks lifts the block, they are worth reconsidering, mainly for Cloud Agents.
- **Claude in Microsoft Foundry**: held in reserve. It could be keyless like the OpenAI models and would work without a personal login, but it is billed per token, needs an Azure Marketplace agreement, and has a small default quota on this subscription. Whether Unity Gateway serves the Messages API for it is untested.
- **An Anthropic API key**: held in reserve. It would work without a personal login, but it is billed per token on top of the subscription, and the key would be a stored secret.

For both:

- **Moving to Databricks on AWS**, where the AWS supported-models page names no eligibility step for these models: rejected for now. It means rebuilding every Terraform root and replacing ADR-0001, ADR-0003, ADR-0004 and ADR-0005, and neither the eligibility nor the model access of a pay-as-you-go AWS account was ever checked. Revisit it only if Smart Routing becomes worth that and Databricks won't unblock its model.

## Consequences

- **Smart Routing doesn't work, and no setting here fixes it.** The model that makes its decisions can't be swapped. Once Databricks unblocks it, whether it routes to a model behind a model provider service still needs testing: the release notes added that as a Beta on 2026-11-18, but an older limitation on the spending page restricts candidates to `system.ai`.
- **Cloud Agents have no Claude models.** The Anthropic provider service stores no credential, so it serves only requests that carry a person's Claude login. A service principal such as `sp-cloud-agents` has none, so Cloud Agents need another source: Foundry, or one of the options held in reserve.
- Claude usage counts against the caller's Claude subscription and its limits. Each Local Host needs a Claude login as well as a Databricks one.
- Foundry models are billed by Azure, not Databricks. The `unity-gateway-monthly` budget doesn't cap those tokens, so external spend needs its own limit. The Operator sets those limits in Unity Gateway, not as Azure or Google Cloud budgets (decided in #16; #18 works out how).
- No key is stored for Foundry or Anthropic. Foundry authenticates with an Azure Unity Catalog service credential, and Anthropic relays the caller's login. Gemini Enterprise does need one: a Google service account JSON key, which the Operator stores by hand as a Unity Catalog secret, never in a committed file or in Terraform state.
- The provider services live in `adb_ixian_forge`, not `system.ai`, so only principals granted `EXECUTE` on them can use them. Unlike `system.ai`, no `account users` grant opens them to everyone.
- A new model joins an agent only by being named exactly, and only if the agent speaks an API the model serves. Claude Code's and Codex's models are named in the Coding Agent Configuration, and Pi's in `agents/write_pi_models.py`, because `ug` doesn't pass Pi the models the configuration names (#17). A model service's `supported_api_types` says which API: `anthropic/v1/messages` for Claude Code, `codex/v1/responses` for Codex, and `codex/v1/responses` or `gemini/v1/streamGenerateContent` for Pi. New versions are added by hand, in Terraform and then where the agent's models are named.
