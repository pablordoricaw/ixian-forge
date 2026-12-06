output "workspace_id" {
  description = "Databricks workspace ID of adb-ixian-forge, which this root configures."
  value       = local.workspace_id
}

output "cloud_agents_application_id" {
  description = "Application ID of sp-cloud-agents. Its OAuth secret is created outside Terraform."
  value       = module.identities.cloud_agents_application_id
}
