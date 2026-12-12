variable "schema" {
  description = "Full name (catalog.schema) of the schema the services go in: the schemas module's models_schema."
  type        = string
}

variable "gemini_project_id" {
  description = "The Google Cloud project the gcp root creates, whose Vertex AI serves Gemini. mise's workspace:plan task takes it from gcloud, so it is never committed."
  type        = string

  # Google's project ID rules: 6 to 30 characters, lowercase letters, digits
  # and hyphens, starting with a letter and not ending with a hyphen.
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.gemini_project_id))
    error_message = "gemini_project_id must be a Google Cloud project ID."
  }
}

variable "operator" {
  description = "The Operator's Databricks username, granted EXECUTE on every service."
  type        = string
}
