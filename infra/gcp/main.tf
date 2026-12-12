# The gcp root: the Google Cloud project whose Vertex AI serves Gemini to Unity
# Gateway through the Gemini Enterprise model provider service (ADR-0007),
# applied by the Operator in their personal Google Cloud account.
#
# No budget is declared here: every model budget lives in Unity Gateway (#18).
#
# The provider signs in with the Operator's Application Default Credentials
# (`gcloud auth application-default login`, infra/README.md). Nothing about the
# project or the billing account is committed.
provider "google" {}

resource "google_project" "gemini" {
  name            = "ixian-forge"
  project_id      = var.project_id
  billing_account = var.billing_account

  # Nothing here runs on a VPC.
  auto_create_network = false

  # Deleting the project would take Vertex AI and the key's service account
  # with it.
  deletion_policy = "PREVENT"
}

resource "google_project_service" "this" {
  for_each = toset([
    "aiplatform.googleapis.com", # Vertex AI, which serves Gemini
    "apikeys.googleapis.com",    # the API key the Operator creates by hand
    "iam.googleapis.com",        # the key's service account and its role
  ])

  project = google_project.gemini.project_id
  service = each.value

  disable_on_destroy = false
}

# ADR-0007 keeps the API key out of Terraform state, so Terraform never creates
# it. It limits what the key can do instead: the Operator binds the key to this
# service account when creating it (infra/README.md), and the account may only
# call models.
resource "google_service_account" "unity_gateway" {
  project      = google_project.gemini.project_id
  account_id   = "sa-unity-gateway"
  display_name = "Unity Gateway"
  description  = "The Gemini Enterprise model provider service in adb-ixian-forge calls Vertex AI as this account, through an API key bound to it."

  depends_on = [google_project_service.this]
}

resource "google_project_iam_custom_role" "gemini_caller" {
  project     = google_project.gemini.project_id
  role_id     = "geminiCaller"
  title       = "Gemini caller"
  description = "Call Gemini models on Vertex AI and nothing else."
  permissions = ["aiplatform.endpoints.predict"]

  depends_on = [google_project_service.this]
}

resource "google_project_iam_member" "unity_gateway_gemini_caller" {
  project = google_project.gemini.project_id
  role    = google_project_iam_custom_role.gemini_caller.id
  member  = google_service_account.unity_gateway.member
}
