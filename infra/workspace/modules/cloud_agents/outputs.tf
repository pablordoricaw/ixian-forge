output "grants" {
  description = "Every grant this module makes, read back from the resources, so a test of the whole root can check them."
  value = [
    for grant in concat(
      [
        databricks_grant.catalog_use,
        databricks_grant.models_use,
        databricks_grant.agent_secrets_use,
        databricks_grant.github_credential_read,
      ],
      values(databricks_grant.model_service_execute),
      ) : {
      securable  = coalesce(grant.catalog, grant.schema, grant.model_service, grant.secret)
      principal  = grant.principal
      privileges = grant.privileges
    }
  ]
}
