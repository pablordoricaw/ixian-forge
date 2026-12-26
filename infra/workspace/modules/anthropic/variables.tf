variable "schema" {
  description = "Full name of the schema the model provider service lives in (catalog.schema)."
  type        = string
}

variable "operator" {
  description = "User name of the Operator, who gets EXECUTE on the model provider service."
  type        = string
}
