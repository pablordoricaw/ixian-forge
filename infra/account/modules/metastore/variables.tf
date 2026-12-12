variable "operator_email" {
  description = "The Operator's Databricks username, the address `az` signed in as. The Operator is the only metastore admin."
  type        = string
}

variable "metastore_name" {
  description = "Name of the metastore Databricks created with the workspace. Changing it forces a new metastore."
  type        = string
}

variable "region" {
  description = "Region of the metastore. Changing it forces a new metastore."
  type        = string
}
