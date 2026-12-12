variable "access_connector_id" {
  description = "Resource id of ac-ixian-forge-foundry, the access connector whose managed identity holds Cognitive Services OpenAI User on the Foundry resource (platform root)."
  type        = string
}

variable "schema" {
  description = "Full name of the schema the model provider service and model service live in (catalog.schema)."
  type        = string
}

variable "operator" {
  description = "User name of the Operator, who gets EXECUTE on the model provider service and every model service."
  type        = string
}
