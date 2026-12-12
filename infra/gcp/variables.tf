variable "project_id" {
  description = "ID of the Google Cloud project to create for Gemini. mise's gcp:plan task takes it from `gcloud config get-value project`, so it is never committed."
  type        = string

  # Google's project ID rules: 6 to 30 characters, lowercase letters, digits
  # and hyphens, starting with a letter and not ending with a hyphen.
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must be a Google Cloud project ID."
  }
}

variable "billing_account" {
  description = "ID of the Operator's Cloud Billing account (XXXXXX-XXXXXX-XXXXXX). mise's gcp:plan task takes the first open one from gcloud, so it is never committed."
  type        = string

  validation {
    condition     = can(regex("^[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}$", var.billing_account))
    error_message = "billing_account must be a bare billing account ID, such as 012345-6789AB-CDEF01, without the billingAccounts/ prefix."
  }
}
