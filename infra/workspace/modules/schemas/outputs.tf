output "models" {
  description = "Full name of the schema for Unity Gateway model provider services and model services."
  value       = databricks_schema.models.id
}

output "agent_secrets" {
  description = "Full name of the schema for the secrets Cloud Agents may read."
  value       = databricks_schema.agent_secrets.id
}
