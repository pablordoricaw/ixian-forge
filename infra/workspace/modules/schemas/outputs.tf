output "models" {
  description = "Full name of the schema for Unity Gateway model provider services and model services."
  value       = databricks_schema.models.id
}

output "agent_secrets" {
  description = "Full name of the schema for Cloud Agents' secrets."
  value       = databricks_schema.agent_secrets.id
}
