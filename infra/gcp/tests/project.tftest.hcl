# Plan-time checks of the gcp root against mock providers.
# terraform test keeps its own in-memory state, so these never touch the
# remote backend or Google Cloud.

mock_provider "google" {}

variables {
  project_id      = "ixian-forge-gemini"
  billing_account = "012345-6789AB-CDEF01"
}

run "the_project_is_the_operators_and_billed_to_their_account" {
  command = plan

  assert {
    condition     = google_project.gemini.project_id == "ixian-forge-gemini"
    error_message = "The project ID must come from var.project_id, so it is never committed."
  }

  assert {
    condition     = google_project.gemini.billing_account == "012345-6789AB-CDEF01"
    error_message = "The project must be linked to the billing account in var.billing_account."
  }

  assert {
    condition     = google_project.gemini.org_id == null && google_project.gemini.folder_id == null
    error_message = "The project lives in the Operator's personal Google Cloud account, outside any organization."
  }

  # A deleted project takes Vertex AI and the key's service account with it.
  assert {
    condition     = google_project.gemini.deletion_policy == "PREVENT"
    error_message = "Terraform must refuse to delete the project."
  }
}

run "vertex_ai_and_what_the_key_needs_are_enabled" {
  command = plan

  assert {
    condition = toset([for s in google_project_service.this : s.service]) == toset([
      "aiplatform.googleapis.com",
      "apikeys.googleapis.com",
      "iam.googleapis.com",
    ])
    error_message = "The project enables Vertex AI, API keys and IAM, and nothing else. No Google Cloud budget: budgets live in Unity Gateway (#18)."
  }

  assert {
    condition     = alltrue([for s in google_project_service.this : s.project == "ixian-forge-gemini"])
    error_message = "The APIs must be enabled on the Gemini project."
  }

  # Disabling an API on destroy breaks whatever else in the project uses it.
  assert {
    condition     = alltrue([for s in google_project_service.this : s.disable_on_destroy == false])
    error_message = "No API may be disabled when Terraform stops managing it."
  }
}

# ADR-0007: Terraform never creates the API key, so it never lands in state. It
# limits what the key can call instead: the key is bound by hand to this
# service account, which may only call Gemini.
run "the_keys_service_account_may_only_call_models" {
  command = plan

  # The role's ID is only known after apply.
  override_resource {
    target          = google_project_iam_custom_role.gemini_caller
    override_during = plan
    values = {
      id = "projects/ixian-forge-gemini/roles/geminiCaller"
    }
  }

  assert {
    condition     = google_service_account.unity_gateway.account_id == "sa-unity-gateway"
    error_message = "The service account the API key is bound to is sa-unity-gateway."
  }

  assert {
    condition     = google_project_iam_custom_role.gemini_caller.permissions == toset(["aiplatform.endpoints.predict"])
    error_message = "The key's role may only call models (aiplatform.endpoints.predict)."
  }

  assert {
    condition     = google_project_iam_member.unity_gateway_gemini_caller.role == "projects/ixian-forge-gemini/roles/geminiCaller"
    error_message = "sa-unity-gateway must hold the gemini caller role."
  }
}

run "a_project_id_google_would_refuse_fails_the_plan" {
  command = plan

  variables {
    project_id = "Not_A_Project"
  }

  expect_failures = [var.project_id]
}

run "a_billing_account_that_is_not_an_id_fails_the_plan" {
  command = plan

  variables {
    billing_account = "billingAccounts/012345-6789AB-CDEF01"
  }

  expect_failures = [var.billing_account]
}
