# Plan-time checks of what sp-cloud-agents may use (issue #10, ADR-0002),
# against mock providers. They plan the whole root, not only the cloud_agents
# module, so they also catch the wrong model services or schema being passed to
# it. terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "azurerm" {
  mock_data "azurerm_databricks_access_connector" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ixian-forge-eastus2/providers/Microsoft.Databricks/accessConnectors/ac-ixian-forge-foundry"
    }
  }
}

mock_provider "databricks" {
  mock_data "databricks_current_user" {
    defaults = {
      user_name = "operator@example.com"
    }
  }
}

variables {
  gemini_project_id = "ixian-forge-gemini"
}

# Computed names, known at plan here so the grants can be compared in full.
override_data {
  target = module.cloud_agents.data.databricks_service_principal.cloud_agents
  values = {
    application_id = "00000000-0000-0000-0000-00000000000a"
  }
}

override_resource {
  target          = module.schemas.databricks_schema.models
  override_during = plan
  values = {
    id = "adb_ixian_forge.models"
  }
}

override_resource {
  target          = module.schemas.databricks_schema.agent_secrets
  override_during = plan
  values = {
    id = "adb_ixian_forge.agent_secrets"
  }
}

override_resource {
  target          = module.foundry.databricks_ai_gateway_model_service.models["gpt-6.1-sol"]
  override_during = plan
  values = {
    name = "model-services/adb_ixian_forge.models.gpt-6-1-sol"
  }
}

override_resource {
  target          = module.foundry.databricks_ai_gateway_model_service.models["gpt-6-astra"]
  override_during = plan
  values = {
    name = "model-services/adb_ixian_forge.models.gpt-6-astra"
  }
}

override_resource {
  target          = module.foundry.databricks_ai_gateway_model_service.models["gpt-6-luna"]
  override_during = plan
  values = {
    name = "model-services/adb_ixian_forge.models.gpt-6-luna"
  }
}

run "cloud_agents_hold_exactly_these_grants" {
  command = plan

  # The whole list, so a broader privilege (ALL_PRIVILEGES, MANAGE) or another
  # object (the provider service, a Gemini or Claude service) fails it too.
  assert {
    condition = {
      for grant in module.cloud_agents.grants : grant.securable => sort(grant.privileges)
      } == {
      "adb_ixian_forge"                                   = tolist(["USE_CATALOG"])
      "adb_ixian_forge.models"                            = tolist(["USE_SCHEMA"])
      "adb_ixian_forge.agent_secrets"                     = tolist(["USE_SCHEMA"])
      "adb_ixian_forge.agent_secrets.github_credential"   = tolist(["READ_SECRET"])
      "model-services/adb_ixian_forge.models.gpt-6-1-sol" = tolist(["EXECUTE"])
      "model-services/adb_ixian_forge.models.gpt-6-astra" = tolist(["EXECUTE"])
      "model-services/adb_ixian_forge.models.gpt-6-luna"  = tolist(["EXECUTE"])
    }
    error_message = "sp-cloud-agents must hold USE_CATALOG on the catalog, USE_SCHEMA on models and agent_secrets, READ_SECRET on github_credential, EXECUTE on the three GPT model services, and nothing else."
  }
}

run "cloud_agents_may_call_only_the_three_gpt_services" {
  command = plan

  assert {
    condition = toset([
      for grant in module.cloud_agents.grants : grant.securable if contains(grant.privileges, "EXECUTE")
      ]) == toset([
      "model-services/adb_ixian_forge.models.gpt-6-1-sol",
      "model-services/adb_ixian_forge.models.gpt-6-astra",
      "model-services/adb_ixian_forge.models.gpt-6-luna",
    ])
    error_message = "EXECUTE must cover exactly gpt-6-1-sol, gpt-6-astra and gpt-6-luna."
  }
}

# READ_SECRET goes on single secrets in agent_secrets. Databricks refuses it on a
# schema (2026-12-27). On the catalog, or on the Gemini key in models, it would
# expose secrets that aren't the Cloud Agents'.
run "no_catalog_or_schema_grants_read_secret" {
  command = plan

  assert {
    condition = alltrue([
      for grant in module.cloud_agents.grants : startswith(grant.securable, "adb_ixian_forge.agent_secrets.") if contains(grant.privileges, "READ_SECRET")
    ])
    error_message = "READ_SECRET may be granted only on a secret in adb_ixian_forge.agent_secrets, never on the catalog or a schema."
  }
}

run "every_grant_goes_to_the_looked_up_service_principal" {
  command = plan

  assert {
    condition     = alltrue([for grant in module.cloud_agents.grants : grant.principal == "00000000-0000-0000-0000-00000000000a"])
    error_message = "Every grant must go to the application ID of the service principal found by name."
  }
}

# Workspace access only, which Omnigent requires. The provider refuses consumer
# access together with it.
run "cloud_agents_have_workspace_access_and_no_other_entitlement" {
  command = plan

  module {
    source = "./modules/cloud_agents"
  }

  variables {
    models_schema        = "adb_ixian_forge.models"
    model_services       = {}
    agent_secrets_schema = "adb_ixian_forge.agent_secrets"
  }

  override_data {
    target = data.databricks_service_principal.cloud_agents
    values = {
      application_id = "00000000-0000-0000-0000-00000000000a"
      sp_id          = "1234567890123456"
    }
  }

  assert {
    condition     = databricks_entitlements.cloud_agents.workspace_access == true
    error_message = "sp-cloud-agents needs workspace access: the Omnigent API refuses it otherwise."
  }

  assert {
    condition = (
      databricks_entitlements.cloud_agents.workspace_consume != true &&
      databricks_entitlements.cloud_agents.databricks_sql_access != true &&
      databricks_entitlements.cloud_agents.allow_cluster_create != true &&
      databricks_entitlements.cloud_agents.allow_instance_pool_create != true
    )
    error_message = "sp-cloud-agents must have no entitlement other than workspace access (ADR-0002)."
  }

  # The numeric ID, not the application ID the grants use.
  assert {
    condition = (
      databricks_entitlements.cloud_agents.service_principal_id == "1234567890123456" &&
      databricks_entitlements.cloud_agents.user_id == null &&
      databricks_entitlements.cloud_agents.group_id == null
    )
    error_message = "The entitlement must go to the service principal found by name, not to a user or group."
  }
}

run "the_service_principal_is_found_by_name" {
  command = plan

  module {
    source = "./modules/cloud_agents"
  }

  variables {
    models_schema        = "adb_ixian_forge.models"
    model_services       = {}
    agent_secrets_schema = "adb_ixian_forge.agent_secrets"
  }

  assert {
    condition     = data.databricks_service_principal.cloud_agents.display_name == "sp-cloud-agents"
    error_message = "The grants must go to sp-cloud-agents, the identity Cloud Agents run as."
  }
}
