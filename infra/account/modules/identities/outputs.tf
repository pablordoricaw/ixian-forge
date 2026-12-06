output "cloud_agents_application_id" {
  description = "Application ID of sp-cloud-agents: the client ID Cloud Agents authenticate with."
  value       = databricks_service_principal.cloud_agents.application_id
}
