output "workspace_url" {
  description = "URL of the adb-ixian-forge workspace. The Operator signs in here with Entra ID."
  value       = "https://${azapi_resource.workspace.output.properties.workspaceUrl}"
}
