variable "models_schema" {
  description = "Full name of the schema the model services live in (catalog.schema)."
  type        = string
}

variable "model_services" {
  description = "The model services Cloud Agents may call, by any stable key. Each value is the service's resource name (model-services/catalog.schema.id)."
  type        = map(string)
}

variable "agent_secrets_schema" {
  description = "Full name of the schema for Cloud Agents' secrets (catalog.schema). Each secret in it needs its own READ_SECRET grant."
  type        = string
}
