output "model_services" {
  description = "Resource name of each model service (model-services/catalog.schema.id), by the Foundry deployment behind it."
  value       = { for deployment, service in databricks_ai_gateway_model_service.models : deployment => service.name }
}
