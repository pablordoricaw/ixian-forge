variable "operator_email" {
  description = "The Operator's address: where the Unity Gateway budget alerts go, and the Databricks username added to metastore-admins. mise's account:plan task takes it from `az account show` (user.name), so it is never committed."
  type        = string
}
