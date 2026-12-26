output "project_id" {
  description = "The Gemini project: the Gemini Enterprise provider service's project_id."
  value       = google_project.gemini.project_id
}

output "unity_gateway_service_account" {
  description = "The service account the Operator creates the JSON key for (infra/README.md)."
  value       = google_service_account.unity_gateway.email
}
